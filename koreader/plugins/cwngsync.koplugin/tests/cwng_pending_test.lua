package.path = table.concat({
    "./?.lua",
    "../?.lua",
    package.path,
}, ";")

local Pending = require("cwng_pending")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s",
            message, tostring(expected), tostring(actual)), 2)
    end
end

local function testLatestCaptureWinsAndALateDeliveryCannotDropIt()
    local queue = {}
    local first = Pending.record(queue, { document = "d1", percentage = 0.2, captured_at = 100 })
    local second = Pending.record(queue, { document = "d1", percentage = 0.3, captured_at = 200 })
    assertEqual(queue.d1.percentage, 0.3, "the later position is the one queued")
    assertEqual(Pending.settle(queue, "d1", { seq = first }), false,
        "delivering the older capture does not clear the newer one")
    assertEqual(queue.d1 ~= nil, true, "still queued")
    assertEqual(Pending.settle(queue, "d1", { seq = second }), true, "delivering the queued capture clears it")
    assertEqual(queue.d1, nil, "and it is gone")
end

local function testUnsentStatusAndHighlightsSurviveALaterPositionOnlyCapture()
    local queue = {}
    Pending.record(queue, { document = "d1", percentage = 1.0, status = "finished",
        annotations = { list = { { annotation_id = "a" } }, deletions = {} } })
    Pending.record(queue, { document = "d1", percentage = 1.0 })
    assertEqual(queue.d1.status, "finished", "status still owed")
    assertEqual(#queue.d1.annotations.list, 1, "highlights still owed")
    Pending.record(queue, { document = "d1", percentage = 1.0,
        annotations = { list = {}, deletions = { "a" } } })
    assertEqual(queue.d1.annotations.deletions[1], "a", "a newer highlight snapshot replaces the old")
end

local function testAQueuedPositionNeverOverwritesNewerReadingElsewhere()
    local entry = { document = "d1", percentage = 0.4, captured_at = 1000 }
    assertEqual(Pending.shouldSendProgress(entry, nil, "me"), true, "nothing on the server")
    assertEqual(Pending.shouldSendProgress(entry, {}, "me"), true, "no position on the server")
    assertEqual(Pending.shouldSendProgress(entry,
        { percentage = 0.6, timestamp = 1500, device_id = "kobo" }, "me"), false,
        "another device read on after this was captured")
    assertEqual(Pending.shouldSendProgress(entry,
        { percentage = 0.1, timestamp = 900, device_id = "kobo" }, "me"), true,
        "the server's position is older than this one")
    assertEqual(Pending.shouldSendProgress(entry,
        { percentage = 0.9, timestamp = 1500, device_id = "me" }, "me"), true,
        "this device's own later push does not block it")
end

local function testStatusIsSentOnlyWhenItSaysSomethingNew()
    assertEqual(Pending.statusToSend("complete", nil), "finished", "finishing a book")
    assertEqual(Pending.statusToSend("complete", "finished"), nil, "already told the server")
    assertEqual(Pending.statusToSend("reading", nil), "reading", "started")
    assertEqual(Pending.statusToSend("abandoned", nil), nil, "on hold is KOReader's own")
    assertEqual(Pending.statusToSend(nil, nil), nil, "a book never marked says nothing")
    assertEqual(Pending.statusToSend("new", "finished"), "unread", "resetting a finished book")
end

local function testSharedPositionUsesObservationTimeWhenAvailable()
    local entry = { captured_at = 120, queued_at = 160 }
    assertEqual(Pending.shouldSendProgress(entry,
        { percentage = 0.7362, observed_timestamp = 100, timestamp = 130 }, "kindle"), true,
        "a later Kobo upload can still represent older reading")
    assertEqual(Pending.shouldSendProgress(entry,
        { percentage = 0.7362, observed_timestamp = 150, timestamp = 160 }, "kindle"), false,
        "a newer Kobo observation beats an older local page captured now")
    assertEqual(Pending.shouldSendProgress(entry,
        { percentage = 0.7362, timestamp = 130 }, "kindle"), true,
        "older servers retain the receipt-versus-queue comparison")
end

local function testAPushThatWaitedOfflineHasToBeNewer()
    local entry = { percentage = 0.3, captured_at = 5000, queued_at = 5000, explicit = true }
    local remote = { percentage = 0.6, observed_timestamp = 5100, timestamp = 5100 }
    assertEqual(Pending.shouldSendProgress(entry, remote, "me", 5110), true, "pressed just now")
    assertEqual(Pending.shouldSendProgress(entry, remote, "me", 90000), false, "read on elsewhere while it waited")
end

local function testRecaptureKeepsTheExplicitPushTimeForTheSamePosition()
    local queue = {}
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 200 })
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 100 })
    assertEqual(queue.d1.captured_at, 200, "an automatic recapture cannot re-date a queued explicit push")

    Pending.record(queue, { document = "d1", progress = "p41", percentage = 0.41, captured_at = 150 })
    assertEqual(queue.d1.captured_at, 150, "a different position keeps its own timestamp")

    queue = {}
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 200, queued_at = 200, explicit = true })
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 200, queued_at = 260 })
    assertEqual(queue.d1.explicit, true, "a Push in the second its page was turned to stays a Push")
    queue = {}
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 200, queued_at = 200 })
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 200, queued_at = 200, explicit = true })
    assertEqual(queue.d1.explicit, true, "also when the automatic capture came first")

    queue = {}
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 90000, queued_at = 90000 })
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 100, queued_at = 100, explicit = true })
    assertEqual(queue.d1.captured_at, 100, "a time from before the clock was set back is dropped")
    assertEqual(queue.d1.explicit, true, "and the Push is kept")
end

local function testMovedMeansAwayFromWhereTheBookOpened()
    assertEqual(Pending.movedSince("/body/p[1]", "/body/p[1]"), false, "opened and closed where it opened")
    assertEqual(Pending.movedSince("/body/p[1]", "/body/p[9]"), true, "read on")
    assertEqual(Pending.movedSince("12", 12), false, "a page number is the same page as its text")
    assertEqual(Pending.movedSince(nil, "/body/p[1]"), true, "no starting point: assume reading")
end

local function testOpeningABookWithoutReadingSendsNoPosition()
    assertEqual(Pending.trimUnmoved({ document = "d1", percentage = 0, progress = "p1",
        status = "reading" }, false), nil, "opened and closed: nothing to say")
    local finished = Pending.trimUnmoved({ document = "d1", percentage = 0.1, progress = "p",
        status = "finished" }, false)
    assertEqual(finished.percentage, nil, "no position from an unmoved book")
    assertEqual(finished.status, "finished", "but marking it finished still counts")
    local highlighted = Pending.trimUnmoved({ document = "d1", percentage = 0.1,
        annotations = { list = {}, deletions = { "x" } } }, false)
    assertEqual(highlighted.annotations.deletions[1], "x", "a deleted highlight still counts")
    local read = Pending.trimUnmoved({ document = "d1", percentage = 0.3, status = "reading" }, true)
    assertEqual(read.percentage, 0.3, "a turned page sends the position")
    assertEqual(read.status, "reading", "and the status")

    -- Read offline, then reopened and closed without moving: the earlier
    -- position is still owed.
    local queue = {}
    Pending.record(queue, { document = "d1", percentage = 0.5, progress = "p50", captured_at = 10 })
    Pending.record(queue, { document = "d1", status = "finished", captured_at = 20 })
    assertEqual(queue.d1.percentage, 0.5, "earlier position kept")
    assertEqual(queue.d1.captured_at, 10, "with the time it was captured")
    assertEqual(queue.d1.status, "finished", "and the new status added")
end

local function testCapturesForAnotherAccountAreNeverSentToThisOne()
    local queue = {}
    Pending.record(queue, { document = "book:7", book_id = 7, status = "finished", owner = "http://a|ann" })
    Pending.record(queue, { document = "d2", percentage = 0.5, status = "reading", owner = "http://a|ann" })
    Pending.record(queue, { document = "d3", percentage = 0.1 }) -- queued before owners were recorded
    Pending.record(queue, { document = "d2", percentage = 0.6, owner = "http://b|bob" })
    assertEqual(queue.d2.status, nil, "nothing carries over from the other account's capture")
    assertEqual(Pending.dropOtherAccounts(queue, "http://b|bob"), 1, "one capture belonged to ann")
    assertEqual(queue["book:7"], nil, "ann's finished book 7 is not marked finished on bob's server")
    assertEqual(queue.d2.percentage, 0.6, "bob's own capture stays")
    assertEqual(queue.d3 ~= nil, true, "an older capture without an owner is this account's")
end

-- A Push past another device's fast clock is dated ahead of this one. Reading
-- on, or pressing Push again, must still count as later.
local function testReadingOnAfterAPushDatedAheadWins()
    local remote = { device_id = "me", progress = "p40", percentage = 0.4, observed_timestamp = 1091 }
    local function sentWith(progress, explicit)
        local _, read_at = Pending.shouldSendProgress({ progress = progress, percentage = 0.4,
            captured_at = 1010, queued_at = 1010, explicit = explicit }, remote, "me", 1010)
        return read_at
    end
    assertEqual(sentWith("p41"), 1091, "the next page turned to")
    assertEqual(sentWith("p41", true), 1091, "and the next Push")
    assertEqual(sentWith("p40"), 1010, "the same page again is not newer reading")
    assertEqual(sentWith("p40", true), 1091, "unless it is pushed again")
end

local function testARecaptureIsSettledOnlyWithTheReadingThatWentOut()
    local sent = { seq = 1, progress = "p40", percentage = 0.4, captured_at = 100 }
    local function stillQueued(change, reading)
        local queue = { d1 = { seq = 2, progress = "p40", percentage = 0.4, captured_at = 100, status = "finished" } }
        for key, value in pairs(change) do queue.d1[key] = value end
        Pending.settle(queue, "d1", sent, reading)
        assertEqual(queue.d1.status, "finished", "what the recapture added stays")
        return queue.d1.progress ~= nil
    end
    assertEqual(stillQueued({}), false, "the same reading has gone out")
    assertEqual(stillQueued({}, {}), true, "unless the delivery failed before the position")
    assertEqual(stillQueued({ progress = "p41" }), true, "another page has not")
    assertEqual(stillQueued({ captured_at = 101 }), true, "nor the same page read again later")
    assertEqual(stillQueued({ explicit = true }), true, "nor a Push of it")
end

local function testACaptureThatCouldNotReadTheFileIsStillThatPush()
    local queue = {}
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, content_digest = "aa",
        captured_at = 1000, queued_at = 1000, explicit = true })
    local sent = {}
    for key, value in pairs(queue.d1) do sent[key] = value end
    Pending.record(queue, { document = "d1", progress = "p40", percentage = 0.4, captured_at = 500, queued_at = 1001 })
    assertEqual(queue.d1.explicit, true, "it stays the reader's own Push")
    assertEqual(queue.d1.captured_at, 1000, "with the Push's time")
    assertEqual(queue.d1.content_digest, "aa", "and the file it was read in")
    Pending.settle(queue, "d1", sent)
    assertEqual(queue.d1, nil, "and is not sent a second time")
end

testACaptureThatCouldNotReadTheFileIsStillThatPush()
testMovedMeansAwayFromWhereTheBookOpened()
testARecaptureIsSettledOnlyWithTheReadingThatWentOut()
testReadingOnAfterAPushDatedAheadWins()
testCapturesForAnotherAccountAreNeverSentToThisOne()
testOpeningABookWithoutReadingSendsNoPosition()
testLatestCaptureWinsAndALateDeliveryCannotDropIt()
testUnsentStatusAndHighlightsSurviveALaterPositionOnlyCapture()
testAQueuedPositionNeverOverwritesNewerReadingElsewhere()
testSharedPositionUsesObservationTimeWhenAvailable()
testAPushThatWaitedOfflineHasToBeNewer()
testRecaptureKeepsTheExplicitPushTimeForTheSamePosition()
testStatusIsSentOnlyWhenItSaysSomethingNew()
print("cwng_pending_test.lua: all tests passed")
