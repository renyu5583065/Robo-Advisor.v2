/**
 * 最小的 Excel（.xlsx）產生器：不用外部套件，在瀏覽器把多個工作表存成一個 .xlsx 檔。
 *
 * .xlsx 其實是一個 zip 壓縮檔，裡面放幾個 XML 檔（活頁簿、每個工作表、樣式）。
 * 這裡用「不壓縮（stored）」的 zip 格式，只需要算 CRC32 檢查碼，程式最短。
 *
 * 用法：
 *   XlsxWriter.download("檔名.xlsx", [
 *     { name: "MPT", header: ["日期", "權重"], formats: ["text", "pct"], rows: [["2022-01-03", 0.1]] },
 *   ]);
 * formats（每欄一個，可省略）："text" 文字、"int" 整數千分位、"num" 兩位小數、"pct" 百分比、
 *   "num4" 四位小數；沒寫的欄位為一般格式。數字欄位放數字，Excel 才能加總、排序。
 */
(function () {
  "use strict";

  // 樣式編號（對應 styles.xml 裡 cellXfs 的順序）
  const STYLE = { general: 0, header: 1, int: 2, num: 3, pct: 4, num4: 5, text: 0 };

  const enc = new TextEncoder(); // 把字串轉成 UTF-8 位元組

  /** XML 特殊字元跳脫，並移除 XML 不允許的控制字元 */
  function esc(text) {
    return String(text)
      .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "")
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  /** 欄號 0 → A、1 → B、26 → AA */
  function colName(i) {
    let s = "";
    for (i += 1; i > 0; i = Math.floor((i - 1) / 26)) s = String.fromCharCode(65 + ((i - 1) % 26)) + s;
    return s;
  }

  /** 一個儲存格：數字存成數值，其他存成文字（inlineStr，不需要共用字串表） */
  function cellXml(value, ref, style) {
    if (value === null || value === undefined || value === "") return "";
    const s = style ? ` s="${style}"` : "";
    if (typeof value === "number" && Number.isFinite(value)) return `<c r="${ref}"${s}><v>${value}</v></c>`;
    return `<c r="${ref}" t="inlineStr"${s}><is><t>${esc(value)}</t></is></c>`;
  }

  /** 一個工作表的 XML：第一列是標題（粗體、凍結），欄寬依標題長度估計 */
  function sheetXml(sheet) {
    const formats = sheet.formats || [];
    const widths = sheet.header.map((h, j) => {
      const len = [...String(h)].reduce((n, ch) => n + (ch.charCodeAt(0) > 255 ? 2 : 1), 0);
      return Math.min(Math.max(len + 2, formats[j] === "text" ? 12 : 10), 40);
    });
    const cols = widths.map((w, j) => `<col min="${j + 1}" max="${j + 1}" width="${w}" customWidth="1"/>`).join("");
    const head = `<row r="1">${sheet.header.map((h, j) => cellXml(h, colName(j) + 1, STYLE.header)).join("")}</row>`;
    const body = sheet.rows.map((row, i) => {
      const r = i + 2;
      return `<row r="${r}">${row.map((v, j) => cellXml(v, colName(j) + r, STYLE[formats[j]] || 0)).join("")}</row>`;
    }).join("");
    return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
      '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>' +
      `<cols>${cols}</cols><sheetData>${head}${body}</sheetData></worksheet>`;
  }

  /** 工作表名稱：Excel 限制 31 字、不可有 : \ / ? * [ ]，且不可重複 */
  function sheetNames(sheets) {
    const used = new Set();
    return sheets.map((sh, i) => {
      let name = String(sh.name || `Sheet${i + 1}`).replace(/[:\\/?*[\]]/g, "_").slice(0, 31);
      while (used.has(name)) name = name.slice(0, 28) + "_" + i;
      used.add(name);
      return name;
    });
  }

  /** 組出 xlsx 裡所有檔案（路徑 → 內容字串） */
  function buildFiles(sheets) {
    const names = sheetNames(sheets);
    const files = {
      "[Content_Types].xml":
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
        '<Default Extension="xml" ContentType="application/xml"/>' +
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' +
        names.map((_, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join("") +
        "</Types>",
      "_rels/.rels":
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>' +
        "</Relationships>",
      "xl/workbook.xml":
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' +
        names.map((n, i) => `<sheet name="${esc(n)}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join("") +
        "</sheets></workbook>",
      "xl/_rels/workbook.xml.rels":
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
        names.map((_, i) => `<Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join("") +
        `<Relationship Id="rId${names.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>` +
        "</Relationships>",
      // 樣式：0 一般、1 標題粗體、2 整數千分位、3 兩位小數、4 百分比兩位、5 四位小數
      "xl/styles.xml":
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="0.0000"/></numFmts>' +
        '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>' +
        '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>' +
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>' +
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
        '<cellXfs count="6">' +
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>' +
        '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>' +
        '<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>' +
        '<xf numFmtId="4" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>' +
        '<xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>' +
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>' +
        "</cellXfs>" +
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>' +
        "</styleSheet>",
    };
    sheets.forEach((sh, i) => { files[`xl/worksheets/sheet${i + 1}.xml`] = sheetXml(sh); });
    return files;
  }

  // ---- zip（stored，不壓縮） ----

  const CRC_TABLE = (() => {
    const t = new Uint32Array(256);
    for (let n = 0; n < 256; n++) {
      let c = n;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      t[n] = c >>> 0;
    }
    return t;
  })();

  function crc32(bytes) {
    let c = 0xffffffff;
    for (let i = 0; i < bytes.length; i++) c = CRC_TABLE[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
    return (c ^ 0xffffffff) >>> 0;
  }

  /** 把 { 路徑: 字串 } 打包成 zip 位元組 */
  function zip(files) {
    const parts = [];
    const central = [];
    let offset = 0;
    const u16 = (v) => [v & 0xff, (v >>> 8) & 0xff];
    const u32 = (v) => [v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff, (v >>> 24) & 0xff];

    Object.entries(files).forEach(([path, text]) => {
      const name = enc.encode(path);
      const data = enc.encode(text);
      const crc = crc32(data);
      // 版本 20、旗標 0x0800（檔名為 UTF-8）、方法 0（stored）、時間日期 0
      const common = [...u16(20), ...u16(0x0800), ...u16(0), ...u16(0), ...u16(0x21),
        ...u32(crc), ...u32(data.length), ...u32(data.length), ...u16(name.length)];
      const local = new Uint8Array([...u32(0x04034b50), ...common, ...u16(0)]);
      parts.push(local, name, data);
      central.push(new Uint8Array([...u32(0x02014b50), ...u16(20), ...common,
        ...u16(0), ...u16(0), ...u16(0), ...u16(0), ...u32(0), ...u32(offset)]), name);
      offset += local.length + name.length + data.length;
    });

    const centralSize = central.reduce((n, b) => n + b.length, 0);
    const count = Object.keys(files).length;
    const end = new Uint8Array([...u32(0x06054b50), ...u16(0), ...u16(0), ...u16(count), ...u16(count),
      ...u32(centralSize), ...u32(offset), ...u16(0)]);
    return new Blob([...parts, ...central, end],
      { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  }

  /** 產生 .xlsx 並觸發瀏覽器下載 */
  function download(filename, sheets) {
    const url = URL.createObjectURL(zip(buildFiles(sheets)));
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  window.XlsxWriter = { download, _build: (sheets) => zip(buildFiles(sheets)) };
})();
