-- Bare hosts use HTTPS. Plain HTTP requires an explicit scheme.

package.path = table.concat({
    "../?.lua",
    "./?.lua",
    package.path,
}, ";")

local function stub(name, value)
    package.loaded[name] = value
end

local shown, dialogs = {}, {}
local typed = ""
-- The fake server: which base URLs answer, which refuse the password, and
-- what each request asked.
local answering, refusing, asked, failing = {}, {}, {}, {}
-- The pairing poll's answers, in order, and the tasks and delays scheduled.
local polls, scheduled = {}, {}

stub("ui/widget/buttondialog", { new = function(_, fields) dialogs[#dialogs + 1] = fields; return fields end })
stub("ui/widget/inputdialog", { new = function(_, fields)
    fields.getInputText = function() return typed end
    fields.onShowKeyboard = function() end
    dialogs[#dialogs + 1] = fields
    return fields
end })
stub("ui/widget/infomessage", { new = function(_, fields) return fields end })
stub("cwng_pairing_screen", { new = function(_, fields) fields.pairing_screen = true; return fields end })
stub("ui/uimanager", {
    show = function(_, widget) shown[#shown + 1] = widget end,
    close = function() end,
    scheduleIn = function(_, delay, task) scheduled[#scheduled + 1] = { delay = delay, task = task } end,
    unschedule = function() end,
    nextTick = function(_, task) task() end,
})
stub("ui/network/manager", { runWhenConnected = function(_, f) f() end })
stub("device", { model = "Kindle", setIgnoreInput = function() end })
stub("json", {})
stub("libs/libkoreader-lfs", {})
stub("logger", { warn = function() end, info = function() end, dbg = function() end })
stub("util", {})
stub("ffi/util", { template = function(text, ...)
    local args = { ... }
    return (text:gsub("%%(%d)", function(n) return tostring(args[tonumber(n)]) end))
end })
stub("gettext", function(text) return text end)

local function base(client) return client.service_url:gsub("/kosync$", "") end
stub("CWNGSyncClient", {
    new = function(_, o)
        function o:pair_start(_, _, callback)
            asked[#asked + 1] = "pair " .. base(self)
            if answering[base(self)] then
                callback(true, { device_code = "dc", user_code = "ABCD-1234", verify_url = base(self) .. "/pair" })
            else
                callback(false, nil, failing[base(self)] or "HTTP 400")
            end
        end
        function o:pair_poll(_, callback)
            local answer = table.remove(polls, 1) or { false, nil, "timeout" }
            callback(answer[1], answer[2], answer[3])
        end
        function o:authorize()
            asked[#asked + 1] = "sign in " .. base(self)
            if answering[base(self)] then return true end
            if refusing[base(self)] then return false, nil, nil end
            return false, nil, "HTTP 400"
        end
        return o
    end,
    statusOf = function(reason) return tonumber(tostring(reason):match("(%d%d%d)")) end,
    plainReason = function(reason) return tostring(reason) end,
    notHttps = function(reason) return tostring(reason):find("wantread", 1, true) ~= nil end,
})
G_reader_settings = { saveSetting = function() end } -- luacheck: ignore

local SetupFlow = require("cwng_setup_flow")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s",
            message, tostring(expected), tostring(actual)), 2)
    end
end

local function newPlugin()
    local plugin = setmetatable({ settings = {}, device_id = "device", path = ".", settings_key = "cwngsync" },
        { __index = SetupFlow })
    function plugin:registerEvents() end
    function plugin:prepareConnectionChange() end
    function plugin:applyReaderDefaults() end
    function plugin:syncLibrary() end
    function plugin:login(_, callback) callback("reader", "secret") end
    return plugin
end

local function reset(servers)
    shown, dialogs, asked, answering, refusing, failing = {}, {}, {}, {}, {}, {}
    for _, server in ipairs(servers) do answering[server] = true end
end

local function press(dialog, label)
    for _, row in ipairs(dialog.buttons) do
        for _, button in ipairs(row) do
            if button.text == label then return button.callback() end
        end
    end
    error("no button " .. label)
end

local function pairingShown()
    for _, widget in ipairs(shown) do
        if widget.pairing_screen then return widget end
    end
end

local function testAnAddressTypedWithoutHttpsFindsAnHttpsOnlyServer()
    reset({ "https://192.0.2.36:8083" })
    local plugin = newPlugin()
    typed = "192.0.2.36:8083"
    plugin:startPairing()
    press(dialogs[#dialogs], "Continue")
    assertEqual(table.concat(asked, ", "), "pair https://192.0.2.36:8083",
        "only HTTPS is tried")
    assert(pairingShown(), "the code is shown")
    assertEqual(pairingShown().code, "ABCD-1234", "the https server's code")
    -- A browser adds http:// to an address typed without one, and this server
    -- refuses http: the address to type must say https.
    assertEqual(pairingShown().address, "https://192.0.2.36:8083/pair", "the address to open says https")
    pairingShown().on_cancel() -- one pairing at a time
end

local function testAPlainHttpServerThatFailsSaysWhy()
    -- Seen on a Kindle: a slow http server timed out, the https attempt then
    -- met a port that speaks no TLS, and the reader was told "wantread".
    reset({})
    failing["http://198.51.100.139:18086"] = "timeout"
    failing["https://198.51.100.139:18086"] = "wantread"
    typed = "http://198.51.100.139:18086"
    newPlugin():startPairing()
    press(dialogs[#dialogs], "Continue")
    assertEqual(#asked, 1, "explicit HTTP only")
    local text = tostring(shown[#shown] and shown[#shown].text)
    assert(text:find("timeout", 1, true), "the http failure is the one shown: " .. text)
    assert(not text:find("wantread", 1, true), "not the https attempt's: " .. text)
end

local function testAnHttpsServerThatFailsSaysWhy()
    -- Behind an https-only proxy the https failure is the informative one.
    reset({})
    failing["http://books.example.com"] = "HTTP 400"
    failing["https://books.example.com"] = "certificate verify failed"
    typed = "books.example.com"
    newPlugin():startPairing()
    press(dialogs[#dialogs], "Continue")
    local text = tostring(shown[#shown] and shown[#shown].text)
    assert(text:find("certificate", 1, true), "the https failure is shown: " .. text)
end

-- Runs the scheduled polls with a clock that moves by each delay, until
-- nothing is scheduled. Returns the delays, in order.
local function runPolls()
    local clock, real_time = os.time(), os.time
    local delays = {}
    os.time = function() return clock end -- luacheck: ignore
    while #scheduled > 0 do
        local next_task = table.remove(scheduled, 1)
        delays[#delays + 1] = next_task.delay
        clock = clock + next_task.delay
        next_task.task()
    end
    os.time = real_time -- luacheck: ignore
    return delays
end

local function testASlowServerIsWaitedOutWhileTheCodeLives()
    -- Seen on a Kindle: a loaded server answered a dozen polls too slowly, the
    -- device gave up with "Lost contact", and the approval arrived for nobody.
    reset({ "http://198.51.100.139:18086" })
    scheduled = {}
    polls = {}
    for _ = 1, 30 do polls[#polls + 1] = { false, nil, "timeout" } end
    polls[#polls + 1] = { false, { status = "slow_down", interval = 10 }, "HTTP 429" }
    polls[#polls + 1] = { true, { status = "approved", username = "reader", password = "app" } }
    local plugin = newPlugin()
    local connected
    function plugin:connectWith(credentials) connected = credentials end
    typed = "http://198.51.100.139:18086"
    plugin:startPairing()
    press(dialogs[#dialogs], "Continue")
    local delays = runPolls()
    assertEqual(connected and connected.username, "reader", "the approval must still be collected")
    assertEqual(delays[#delays], 10, "and a server asking to slow down is polled less often")
end

local function testAServerThatNeverAnswersIsReportedWhenTheCodeRunsOut()
    reset({ "http://198.51.100.139:18086" })
    scheduled = {}
    polls = {}
    local plugin = newPlugin()
    function plugin:connectWith() error("nothing was approved") end
    typed = "http://198.51.100.139:18086"
    plugin:startPairing()
    press(dialogs[#dialogs], "Continue")
    local delays = runPolls()
    local waited = 0
    for _, delay in ipairs(delays) do waited = waited + delay end
    assert(waited >= 600, "polling must last as long as the code, not " .. waited .. " s")
    local text = tostring(shown[#shown] and shown[#shown].text)
    assert(text:find("Lost contact", 1, true), "the reader is told the server went quiet: " .. text)
end

local function testAPlainHttpServerIsAskedOnce()
testASlowServerIsWaitedOutWhileTheCodeLives()
testAServerThatNeverAnswersIsReportedWhenTheCodeRunsOut()
    reset({ "http://192.168.1.20:8083" })
    typed = "http://192.168.1.20:8083"
    newPlugin():startPairing()
    press(dialogs[#dialogs], "Continue")
    assertEqual(table.concat(asked, ", "), "pair http://192.168.1.20:8083", "one request when http answers")
    assert(pairingShown(), "the code is shown")
    assertEqual(pairingShown().address, "192.168.1.20:8083/pair", "plain http needs no scheme to type")
    pairingShown().on_cancel() -- one pairing at a time
end

local function testAnAddressTypedWithASchemeIsTakenAtItsWord()
    reset({ "https://192.0.2.36:8083" })
    typed = "http://192.0.2.36:8083"
    newPlugin():startPairing()
    press(dialogs[#dialogs], "Continue")
    assertEqual(table.concat(asked, ", "), "pair http://192.0.2.36:8083", "no other scheme is tried")
    assertEqual(pairingShown(), nil, "no code")
end

local function testAFailedAddressIsOfferedAgainWithoutTheGuessedScheme()
    reset({})
    local plugin = newPlugin()
    typed = "192.0.2.36:8083"
    plugin:startPairing()
    press(dialogs[#dialogs], "Continue")
    assertEqual(#asked, 1, "HTTPS only")
    assert(tostring(shown[#shown].text):find("192.0.2.36:8083", 1, true), "the failure names the address")
    -- Offered back as typed, the next try still tries both.
    plugin:startPairing()
    assertEqual(dialogs[#dialogs].input, "192.0.2.36:8083", "offered as it was typed")
    reset({})
    plugin.settings.server = "https://books.example.com"
    plugin.last_typed_server = nil
    plugin:startPairing()
    assertEqual(dialogs[#dialogs].input, "https://books.example.com", "a scheme the reader chose is kept")
end

local function testSigningInFindsAnHttpsOnlyServerToo()
    reset({ "https://192.0.2.36:8083" })
    local plugin = newPlugin()
    typed = "192.0.2.36:8083"
    plugin:showConnectChoices()
    press(dialogs[#dialogs], "Sign in with username and password")
    press(dialogs[#dialogs], "Continue")
    assertEqual(table.concat(asked, ", "), "sign in https://192.0.2.36:8083",
        "only HTTPS is tried")
    assertEqual(plugin.settings.server, "https://192.0.2.36:8083", "and the address that worked is kept")
end

local function testTheFirstLibraryFillWaitsLikeSyncNow()
    -- #2329: automatic syncs give up after a few seconds a request. The fill
    -- that starts right after connecting is the one the reader is watching,
    -- so it must not be taken for one.
    reset({ "https://192.0.2.36:8083" })
    local plugin = newPlugin()
    local opts
    function plugin:syncLibrary(o) opts = o end
    typed = "192.0.2.36:8083"
    plugin:showConnectChoices()
    press(dialogs[#dialogs], "Sign in with username and password")
    press(dialogs[#dialogs], "Continue")
    assert(opts, "connecting starts the library sync")
    assertEqual(opts.after_setup, true, "as the first fill, with the long limits")
end

local function testAPasswordRefusedOverHttpIsNotSentAgain()
    reset({})
    refusing["http://192.168.1.20:8083"] = true
    typed = "http://192.168.1.20:8083"
    newPlugin():showConnectChoices()
    press(dialogs[#dialogs], "Sign in with username and password")
    press(dialogs[#dialogs], "Continue")
    assertEqual(table.concat(asked, ", "), "sign in http://192.168.1.20:8083", "the server answered: once")
    assert(tostring(shown[#shown].text):find("not accepted", 1, true), "and the reader is told why")
end

-- #2329: setup makes the library KOReader's home; turning the library off
-- must give the reader back what they had, except what they changed since.
local function testTurningTheLibraryOffGivesTheReaderTheirHomeBack()
    local data = { home_dir = "/sdcard/Books", start_with = "history", collate = "title" }
    local saved_settings = G_reader_settings
    G_reader_settings = { -- luacheck: ignore
        readSetting = function(_, key) return data[key] end,
        saveSetting = function(_, key, value) data[key] = value end,
        delSetting = function(_, key) data[key] = nil end,
        isTrue = function(_, key) return data[key] == true end,
        makeTrue = function(_, key) data[key] = true end,
        flush = function() end,
    }
    package.loaded["util"].directoryExists = function() return true end
    local root = "/sdcard/Books/CWNG Library"
    local plugin = setmetatable({ settings = {} }, { __index = SetupFlow })
    function plugin:getLibraryRoot() return root end
    function plugin:getBooksFolder() return root end
    function plugin:showLibrary() end

    plugin:applyReaderDefaults()
    assertEqual(data.home_dir, root, "setup makes the library the home folder")
    assertEqual(data.lock_home_folder, true, "and locks it")
    data.collate = "size" -- the reader's own choice since

    plugin:restoreReaderDefaults()
    assertEqual(data.home_dir, "/sdcard/Books", "the reader's home folder comes back")
    assertEqual(data.lock_home_folder, nil, "unlocked, as it was")
    assertEqual(data.start_with, "history", "KOReader starts where it used to")
    assertEqual(data.reverse_collate, nil, "a setting that was not set is not left set")
    assertEqual(data.collate, "size", "a setting the reader changed since is theirs")
    plugin:applyReaderDefaults()
    assertEqual(data.home_dir, root, "setting the library up again works as the first time")

    package.loaded["util"].directoryExists = nil
    G_reader_settings = saved_settings -- luacheck: ignore
end

-- #2693: the sign-in copied from cwasync got a 401 on every sync, unnoticed.
local function testARefusedSignInIsAskedAboutOnceAndNotOverABook()
    reset({ "https://books.example.com" })
    local plugin = newPlugin()
    plugin.settings = { server = "https://books.example.com", username = "reader", password = "old" }
    function plugin:isConfigured() return self.settings.password ~= nil end

    plugin.ui = { document = {} }
    plugin:signInRefused()
    assertEqual(#dialogs, 0, "nothing covers an open book")

    plugin.ui = {}
    plugin:askAboutRefusedSignIn()
    assertEqual(#dialogs, 1, "asked once the book is closed")
    assertEqual(dialogs[1].title:find("books.example.com did not accept", 1, true), 1, "says what is wrong")
    assertEqual(plugin.settings.password, "old", "the sign-in is kept until another works")
    plugin:signInRefused()
    assertEqual(#dialogs, 1, "not asked again on every sync")

    press(dialogs[1], "Sign in with username and password")
    typed = "https://books.example.com"
    press(dialogs[2], "Continue")
    assertEqual(plugin.settings.password, "secret", "connected with the new sign-in")
    plugin:signInRefused()
    assertEqual(#dialogs, 3, "a later refusal is asked about")
end

testARefusedSignInIsAskedAboutOnceAndNotOverABook()
testTurningTheLibraryOffGivesTheReaderTheirHomeBack()
testTheFirstLibraryFillWaitsLikeSyncNow()
testAnAddressTypedWithoutHttpsFindsAnHttpsOnlyServer()
testAPlainHttpServerIsAskedOnce()
testAPlainHttpServerThatFailsSaysWhy()
testAnHttpsServerThatFailsSaysWhy()
testAnAddressTypedWithASchemeIsTakenAtItsWord()
testAFailedAddressIsOfferedAgainWithoutTheGuessedScheme()
testSigningInFindsAnHttpsOnlyServerToo()
testAPasswordRefusedOverHttpIsNotSentAgain()

print("cwng_setup_flow tests passed")
