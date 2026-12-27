import SwiftUI

extension Color {
    init(rgb: Int) {
        self.init(red: Double((rgb >> 16) & 255) / 255,
                  green: Double((rgb >> 8) & 255) / 255, blue: Double(rgb & 255) / 255)
    }
    static let paper = Color(rgb: 0xF8F5EC)
    static let ink = Color(rgb: 0x172E2D)
    static let muted = Color(rgb: 0x536462)
    static let rust = Color(rgb: 0xA3361A)
    static let pine = Color(rgb: 0x116956)
    static let citrus = Color(rgb: 0xFF683E)
}

struct Sleeve: View {
    var index: Int
    private let palettes = [
        [0x172E40, 0xE96A45, 0xFFD88B, 0x426F78, 0x1D4956, 0x102D3C],
        [0x215778, 0x8CCBC5, 0xFFF0BC, 0x367E93, 0x235971, 0x113553],
        [0x443661, 0xEC98A2, 0xFFE0B0, 0x90659C, 0x593E74, 0x292444],
        [0xEF7436, 0xFFCE6B, 0xFFF4C4, 0xDB7633, 0x9B4229, 0x52272A],
        [0x295D5C, 0xB9D9AE, 0xFFECA7, 0x649A7B, 0x327566, 0x143F42]
    ]
    var body: some View {
        Canvas { ctx, size in
            let w = size.width, h = size.height
            let colors = palettes[index % palettes.count].map { Color(rgb: $0) }
            func point(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: w*x, y: h*y) }
            func disk(_ x: CGFloat, _ y: CGFloat, _ r: CGFloat) -> Path {
                Path(ellipseIn: CGRect(x: w*(x-r), y: h*y-w*r, width: w*r*2, height: w*r*2))
            }
            ctx.fill(Path(CGRect(origin: .zero, size: size)),
                     with: .linearGradient(Gradient(colors: [colors[0], colors[1]]),
                                           startPoint: .zero, endPoint: point(0, 0.76)))
            let sun: CGFloat = [0.64, 0.33, 0.5, 0.72, 0.36][index % 5]
            for i in 0..<42 {
                let x = CGFloat((i * 71) % 103) / 103
                let y = CGFloat((i * i * 7 + i * 19 + 3) % 47) / 100
                ctx.fill(disk(x, y, i % 4 == 0 ? 0.004 : 0.002), with: .color(.paper.opacity(0.85)))
            }
            for i in 1...4 {
                ctx.stroke(disk(sun, 0.38, 0.18 + 0.031 * CGFloat(i)),
                           with: .color(colors[2].opacity(0.3)), lineWidth: w / 500)
            }
            ctx.fill(disk(sun, 0.38, 0.18), with: .color(colors[2]))
            for i in 0...2 {
                let offset = CGFloat(i) * 0.11
                var mountain = Path()
                mountain.move(to: point(0, 1))
                for j in 0...60 {
                    let x = CGFloat(j)/60
                    let phase = CGFloat(index + i) * 2.3
                    let y = 0.52 + offset + 0.075 * sin(8*x+phase) + 0.024 * sin(19*x-phase)
                    mountain.addLine(to: point(x,y))
                }
                mountain.addLine(to: point(1,1))
                mountain.closeSubpath()
                ctx.fill(mountain, with: .color(colors[3+i]))
            }
            var river = Path()
            river.move(to: point(0.58,0.68))
            river.addCurve(to: point(0.17,1), control1: point(1.12,0.81), control2: point(0.34,0.85))
            river.addLine(to: point(0.53,1))
            river.addCurve(to: point(0.58,0.68), control1: point(0.5,0.88), control2: point(1.13,0.81))
            ctx.fill(river, with: .color(colors[2]))
        }
        .aspectRatio(1, contentMode: .fit)
        .accessibilityHidden(true)
    }
}

struct Record: View {
    var body: some View {
        GeometryReader { geo in
            let s = geo.size.height
            ZStack(alignment: .leading) {
                ZStack {
                    Circle().fill(Color.ink)
                    ForEach(0..<20, id: \.self) { n in
                        Circle().stroke(.white.opacity(n % 4 == 0 ? 0.26 : 0.1),
                                        lineWidth: 0.8).padding(CGFloat(n + 1) * s / 68)
                    }
                    Circle().fill(Color.citrus).padding(s * 0.31)
                    Circle().fill(Color.paper).padding(s * 0.473)
                }.frame(width: s, height: s).offset(x: s * 0.45)
                Sleeve(index: 0).frame(width: s, height: s)
                    .overlay(alignment: .topLeading) {
                        Text("MV   /   05").font(.caption2.monospaced().bold())
                            .tracking(2).foregroundStyle(Color.paper).padding(12)
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 5))
                    .shadow(color: .black.opacity(0.2), radius: 5, x: 4, y: 2)
            }
        }.aspectRatio(1.45, contentMode: .fit).accessibilityHidden(true)
    }
}
