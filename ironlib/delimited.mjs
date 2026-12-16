// Browser-only single-line subset of xlsx_spec, transferred from DRAgoWing's heatmap.
// Callers own blank-line filtering, trimming, shape, labels and cell interpretation.
function checkSeparator(sep) {
  if (sep !== "," && sep !== "\t") throw Error("delimiter must be comma or tab");
}

export function parseDelimitedRecord(line, sep = ",") {
  checkSeparator(sep);
  if (/[\r\n]/.test(line)) throw Error("expected one physical line");
  if (!line) return [];
  const out = [];
  let cur = "", inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (inQuotes) {
      if (ch !== '"') cur += ch;
      else if (line[i + 1] === '"') { cur += '"'; i++; }
      else {
        inQuotes = false;
        if (i + 1 < line.length && line[i + 1] !== sep) throw Error("unexpected text after quote");
      }
    } else if (ch === sep) {
      out.push(cur);
      cur = "";
    } else if (ch === '"' && !cur) inQuotes = true;
    else cur += ch;
  }
  if (inQuotes) throw Error("unterminated quoted field");
  out.push(cur);
  return out;
}

export function formatDelimitedRecord(row, sep = ",") {
  checkSeparator(sep);
  return row.map(value => {
    const s = String(value ?? "");
    return s.includes(sep) || /["\r\n]/.test(s) || (row.length === 1 && !s)
      ? '"' + s.replaceAll('"', '""') + '"' : s;
  }).join(sep);
}
