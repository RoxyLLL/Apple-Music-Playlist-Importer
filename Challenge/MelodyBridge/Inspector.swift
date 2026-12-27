import SwiftUI

struct Inspector: View {
    let row: Match
    let index: Int
    let selected: Track?
    let finish: (Track?) -> Void
    @State private var inspected: String?
    @State private var showHint = false
    private var review: Bool { row.automatic == nil }
    private var current: Evidence? {
        row.candidates.first { $0.id == (inspected ?? selected?.id) } ?? row.candidates.first
    }

    @ViewBuilder var body: some View {
        Eyebrow(review ? "Sleeve detective" : "Match evidence")
        HStack(spacing: 14) {
            Sleeve(index: index).frame(width: 66, height: 66).cornerRadius(6)
            VStack(alignment: .leading, spacing: 4) {
                Text(row.source.title).heading(25)
                Text("\(row.source.artist) · \(row.source.duration)").font(.subheadline)
                Text(row.source.edition).font(.footnote).foregroundStyle(Color.muted)
            }
        }
        if review {
            Label(Library.note, systemImage: "text.book.closed").font(.subheadline)
                .padding(14).background(Color(rgb: 0xF2E6CB), in: RoundedRectangle(cornerRadius: 14))
        } else if row.id == "rain" {
            Text("Both songs scored 55. Your sleeve check added a title link worth 42 points for this session.").font(.subheadline).copyStyle()
        } else {
            Text(row.id == "road" ? "The exact title belongs to a different artist. Compare it with the translated release below." :
                    "Compare the candidates. Tap a recording to see how it scored.").font(.subheadline).copyStyle()
        }
        ForEach(row.candidates) { item in
            let active = current?.id == item.id
            Button {
                inspected = item.id
                showHint = false
            } label: {
                HStack {
                    Image(systemName: active ? "largecircle.fill.circle" : "circle").foregroundStyle(Color.pine)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(item.track.title).font(.headline)
                        Text("\(item.track.artist) · \(item.track.duration)").font(.footnote)
                        Text(item.track.edition).font(.footnote).foregroundStyle(Color.muted)
                    }
                    Spacer()
                    Text("\(item.points)").font(.title3.monospacedDigit().bold())
                }
                .multilineTextAlignment(.leading).padding(12)
                .background(active ? Color(rgb: 0xE1EDE4) : .white.opacity(0.64), in: RoundedRectangle(cornerRadius: 14))
                .overlay(RoundedRectangle(cornerRadius: 14).stroke(active ? Color.pine : Color.clear, lineWidth: 1.5))
                .contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityIdentifier("candidate-\(item.id)")
                .accessibilityAddTraits(active ? [.isSelected] : [])
        }
        if let evidence = current {
            VStack(alignment: .leading, spacing: 9) {
                signal(evidence.title == 42 ? "Translated title" : evidence.title == 45 ? "Same title" : "No title link", evidence.title)
                signal(evidence.artist == 0 ? "Different artist" : evidence.track.artist == row.source.artist ? "Same artist" : "Artist alias", evidence.artist)
                signal("Time gap · \(abs(row.source.seconds - evidence.track.seconds))s", evidence.time)
                signal(evidence.version < 0 ? "Live / studio conflict" : "Same version", evidence.version)
            }
            if review {
                if showHint {
                    Text("That’s track 02. Look for track 07 on the global edition.").foregroundStyle(Color.rust)
                }
                Primary("Link “\(evidence.track.title)”", "link") {
                    if evidence.track.edition.hasSuffix("Track 07") { finish(evidence.track) }
                    else { showHint = true }
                }
            } else {
                Primary("Return with aliases", "arrow.uturn.backward") { finish(nil) }
            }
        }
    }

    private func signal(_ text: String, _ value: Int) -> some View {
        HStack {
            Text(text).font(.subheadline)
            Spacer()
            Text(value > 0 ? "+\(value)" : "\(value)").font(.subheadline.monospaced().bold())
        }.foregroundStyle(value > 0 ? Color.pine : Color.rust)
    }
}
