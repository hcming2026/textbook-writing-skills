// pdftool links in.pdf  每行“所在页 落点页”，按阅读顺序；末行 PAGES 总页数
// pdftool text  in.pdf  逐页文字，页首以换页符分隔
import PDFKit
let a = CommandLine.arguments
guard a.count == 3, let d = PDFDocument(url: URL(fileURLWithPath: a[2])) else { print("打不开 PDF"); exit(2) }
for i in 0..<d.pageCount {
  let p = d.page(at: i)!
  if a[1] == "text" { print("\u{0C}" + (p.string ?? "")); continue }
  var rows: [(CGFloat, CGFloat, Int)] = []
  for x in p.annotations {
    let dest = x.destination ?? (x.action as? PDFActionGoTo)?.destination
    if let q = dest?.page { rows.append((x.bounds.maxY, x.bounds.minX, d.index(for: q) + 1)) }
  }
  rows.sort { abs($0.0 - $1.0) > 1 ? $0.0 > $1.0 : $0.1 < $1.1 }
  for r in rows { print(i + 1, r.2) }
}
if a[1] == "links" { print("PAGES", d.pageCount) }
