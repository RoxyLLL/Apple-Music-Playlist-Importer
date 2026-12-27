import Foundation

let matches = Library.matches
let expected: [String?] = ["a", "d", "f", "h", nil]
precondition(matches.map { $0.automatic?.id } == expected)
precondition(matches.map { $0.exact?.id } == ["b", "d", nil, "h", nil])
precondition(matches[0].candidates.map(\.id) == ["a","b","c"])
precondition(matches[0].candidates[2].version < 0)
precondition(matches[2].candidates.first?.points == 97)
precondition(matches[4].candidates.map(\.points) == [55,55])
precondition(Matcher.key("Métro — #９") == Matcher.key("metro9"))
let source = Library.playlist[0]
func candidate(_ id: String, _ time: Int, live: Bool = false) -> Track {
    Track(id, source.title, source.artist, time, "Test", live: live)
}
func auto(_ tracks: [Track]) -> Track? { Matcher.find(source, in: tracks).automatic }
precondition(auto([]) == nil)
precondition(auto([candidate("1", 222, live: true)]) == nil)
precondition(auto([candidate("1", 228)]) != nil)
precondition(auto([candidate("1", 229)]) == nil)
precondition(auto([candidate("1", 222), candidate("2", 223)]) == nil)
precondition(auto([Track("1","The Path of the Moon","Other",222,"Test")]) == nil)
precondition(auto([Track("1","Moonlit Road","Other",222,"Test")]) == nil)
var session = Session()
precondition(session.remaining.map(\.id) == ["rain"] && session.recovered == 2)
session.learn(matches[0].candidates[1].track, for: matches[0])
precondition(session.selected(matches[0])?.id == "a")
session.learn(matches[4].candidates[1].track, for: matches[4])
let learned = session.resolved(matches[4])
precondition(learned.candidates.map(\.points) == [97,55])
precondition(learned.automatic?.id == "k" && Session().remaining.count == 1)
precondition(session.remaining.isEmpty && session.recovered == 3)
precondition(session.export.split(separator: "\n").count == 5)
precondition(session.export.contains("After the Rain → Clear Skies"))
let encoder = JSONEncoder()
encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
try encoder.encode(matches + [learned]).write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
print("Offline matching and session checks passed.")
