const fs = require('node:fs');
const path = require('node:path');
const { Automizer, ModifyImageHelper, NullLogger } = require('pptx-automizer');

const all = (node, tag) => Array.from(node.getElementsByTagName(tag));
const first = (node, tag) => node.getElementsByTagName(tag).item(0);
const remove = node => node.parentNode.removeChild(node);

// 中文段落仅差一两个字时小幅收紧字距，保留字号与原文。字号、字距均以 1/100 pt 计。
function fitLine(shape, run, line) {
  if (!/^[\p{Script=Han}，。、；：！？“”0-9 ]+$/u.test(line)) return;
  const box = first(shape, 'a:xfrm');
  if (!box) return;
  const width = Number(first(box, 'a:ext').getAttribute('cx')) / 127;
  const style = first(run, 'a:rPr');
  const size = Number(style.getAttribute('sz'));
  const units = line.length - (line.match(/[0-9 ]/g) || []).length / 2;
  const excess = (units * size - width * 0.98) / line.length;
  if (excess > 0 && excess <= size * 0.10) style.setAttribute('spc', -Math.ceil(excess));
}

// 每行沿用样板的段落和文字样式，只为强调短语拆分文字片段。
function fillText(shape, value, bold) {
  const body = first(shape, 'p:txBody') || first(shape, 'a:txBody');
  const paragraphs = all(body, 'a:p');
  const base = first(paragraphs[0], 'a:r');
  for (const p of paragraphs) body.removeChild(p);
  for (const line of value.split(/\r?\n/)) {
    const p = paragraphs[0].cloneNode(true);
    const style = first(p, 'a:pPr');
    if (style) style.setAttribute('hangingPunct', '0');
    const end = first(p, 'a:endParaRPr');
    for (const r of all(p, 'a:r')) p.removeChild(r);
    function append(text, emphasis) {
      const run = base.cloneNode(true);
      first(run, 'a:t').textContent = text;
      fitLine(shape, run, line);
      if (emphasis) first(run, 'a:rPr').setAttribute('b', '1');
      p.insertBefore(run, end);
    }
    const parts = bold ? line.split(bold) : [line];
    parts.forEach((part, index) => {
      if (index) append(bold, true);
      if (part || !line) append(part, false);
    });
    body.appendChild(p);
  }
}

function fillTable(shape, rows) {
  const trs = all(shape, 'a:tr');
  const height = trs.reduce((sum, tr) => sum + Number(tr.getAttribute('h')), 0);
  for (const tr of trs.slice(rows.length)) tr.parentNode.removeChild(tr);
  rows.forEach((row, i) => {
    const cells = all(trs[i], 'a:tc');
    if (cells.length !== row.length) throw new Error('原生表格列数不符');
    trs[i].setAttribute('h', Math.round(height / rows.length));
    row.forEach((text, k) => fillText(cells[k], text));
  });
}

// 清除样例图的裁切。完整显示时居中缩放图框，铺满时仅裁两侧或上下。
function fitImage(shape, image) {
  const box = first(shape, 'a:xfrm');
  const offset = first(box, 'a:off');
  const size = first(box, 'a:ext');
  const ratio = image.width / image.height / (size.getAttribute('cx') / size.getAttribute('cy'));
  const wide = ratio > 1;
  const fraction = wide ? 1 / ratio : ratio;
  const crop = first(shape, 'a:srcRect');
  if (crop) crop.parentNode.removeChild(crop);
  first(shape, 'p:cNvPr').setAttribute('descr', image.description);
  if (image.fit === 'contain') {
    const axis = wide ? 'y' : 'x';
    const length = Number(size.getAttribute('c' + axis));
    offset.setAttribute(axis, Math.round(Number(offset.getAttribute(axis)) + length * (1 - fraction) / 2));
    size.setAttribute('c' + axis, Math.round(length * fraction));
  } else {
    const rect = shape.ownerDocument.createElement('a:srcRect');
    for (const side of wide ? ['l', 'r'] : ['t', 'b']) {
      rect.setAttribute(side, Math.round((1 - fraction) * 50000));
    }
    const fill = first(shape, 'p:blipFill');
    fill.insertBefore(rect, first(fill, 'a:stretch'));
  }
}

// 0.9.4 删除了原样板页，但会留下对应的关系文件和备注，须一并清理。
async function save(deck, output, title, count) {
  const zip = await deck.getJSZip();
  const archive = deck.rootTemplate.archive;
  const types = await archive.readXml('[Content_Types].xml');
  for (const file of Object.keys(zip.files)) {
    const part = /^ppt\/(?:slides\/_rels\/slide|notesSlides\/(?:_rels\/)?notesSlide)(\d+)\.xml(?:\.rels)?$/.exec(file);
    if (part && !zip.file('ppt/slides/slide' + part[1] + '.xml')) zip.remove(file);
  }
  for (const entry of all(types, 'Override')) {
    if (!zip.file(entry.getAttribute('PartName').slice(1))) remove(entry);
  }
  zip.file('[Content_Types].xml', types.toString());
  const app = await archive.readXml('docProps/app.xml');
  for (const tag of ['Slides', 'Notes']) {
    const field = first(app, tag);
    if (field) field.textContent = String(count);
  }
  for (const tag of ['HeadingPairs', 'TitlesOfParts']) all(app, tag).forEach(remove);
  zip.file('docProps/app.xml', app.toString());
  const core = await archive.readXml('docProps/core.xml');
  for (const [tag, value] of [['dc:title', title], ['dc:subject', '教学课件']]) {
    const field = first(core, tag);
    if (field) field.textContent = value;
  }
  zip.file('docProps/core.xml', core.toString());
  for (const name of Object.keys(zip.files)) if (zip.files[name].dir) delete zip.files[name];
  fs.writeFileSync(output, await zip.generateAsync({ type: 'nodebuffer', compression: 'DEFLATE' }));
}

async function write({ template, title, pages }, output) {
  const deck = new Automizer({
    removeExistingSlides: true, cleanup: true, logger: new NullLogger(),
  }).loadRoot(template).load(template, 'theme');
  let number = 0;
  for (const [index, page] of pages.entries()) {
    deck.addSlide('theme', page.source_slide, slide => {
      for (const [name, text] of Object.entries(page.texts)) {
        slide.modifyElement(name, shape => fillText(shape, text, page.bold[name]));
      }
      for (const [name, rows] of Object.entries(page.tables)) {
        slide.modifyElement(name, shape => fillTable(shape, rows));
      }
      for (const [name, image] of Object.entries(page.images)) {
        const filename = 'lesson-' + (++number) + path.extname(image.path);
        deck.loadMediaBuffer(filename, fs.readFileSync(image.path));
        slide.modifyElement(name, [ModifyImageHelper.setRelationTarget(filename),
          shape => fitImage(shape, image)]);
      }
      slide.modify(async (xml, target) => {
        const archive = target.targetArchive;
        const rels = await archive.readXml(target.targetRelsPath);
        const embeds = new Set(all(xml, 'a:blip').map(el => el.getAttribute('r:embed')));
        for (const rel of all(rels, 'Relationship')) {
          if (rel.getAttribute('Type').endsWith('/image') && !embeds.has(rel.getAttribute('Id'))) remove(rel);
        }
        archive.writeXml(target.targetRelsPath, rels);
        const part = 'ppt/notesSlides/notesSlide' + target.targetNumber + '.xml';
        const notes = await archive.readXml(part);
        const body = all(notes, 'p:sp').find(s => first(s, 'p:ph')?.getAttribute('type') === 'body');
        if (!body) throw new Error(page.page_id + ' 样板缺少讲者备注框');
        fillText(body, page.speaker_notes);
        const numberField = all(notes, 'a:fld').find(f => f.getAttribute('type') === 'slidenum');
        if (numberField) first(numberField, 'a:t').textContent = String(index + 1);
        archive.writeXml(part, notes);
      });
    });
  }
  await save(deck, output, title, pages.length);
}

write(JSON.parse(fs.readFileSync(0, 'utf8')), process.argv[2]).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
