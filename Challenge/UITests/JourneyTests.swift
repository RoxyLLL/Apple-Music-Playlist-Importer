import XCTest

final class JourneyTests: XCTestCase {
    @MainActor
    func testJourney() throws {
        let app = XCUIApplication()
        app.launch()
        func snapshot(_ name: String) {
            let picture = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
            picture.name = name
            picture.lifetime = .keepAlways
            add(picture)
        }
        func tap(_ name: String) throws {
            let button = app.buttons[name].firstMatch
            guard button.waitForExistence(timeout: 8) else {
                XCTFail("Missing button \(name): \(app.debugDescription)")
                throw NSError(domain: "MissingButton", code: 1)
            }
            if !button.isHittable { app.swipeUp() }
            button.tap()
            Thread.sleep(forTimeInterval: 0.65)
        }
        XCTAssertTrue(app.buttons["Check my playlist"].waitForExistence(timeout: 12))
        snapshot("01-Cover")
        try tap("Check my playlist")
        snapshot("02-Titles")
        try tap("Try artist & title aliases")
        snapshot("03-Aliases")
        try tap("track-0")
        snapshot("04-Compare")
        try tap("candidate-b")
        XCTAssertTrue(app.staticTexts["Different artist"].exists)
        try tap("Return with aliases")
        try tap("Find the missing song")
        snapshot("05-Review")
        try tap("Link “Window Seat”")
        XCTAssertTrue(app.staticTexts["That’s track 02. Look for track 07 on the global edition."].exists)
        try tap("candidate-k")
        try tap("Link “Clear Skies”")
        try tap("track-4")
        XCTAssertTrue(app.staticTexts["Translated title"].exists)
        snapshot("06-Learned")
        try tap("Return with aliases")
        try tap("See the restored playlist")
        snapshot("07-Result")
        XCTAssertTrue(app.staticTexts["Clear Skies"].exists)
        try tap("Start over")
        XCTAssertTrue(app.buttons["Check my playlist"].exists)
    }
}
