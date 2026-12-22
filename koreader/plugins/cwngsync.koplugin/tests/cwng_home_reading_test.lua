-- The library home's Reading tab against KOReader's own records for each
-- book (#2732): BookList's cached info, the sidecar, and the reading history.
-- KOReader's UI modules are inert stand-ins; the status logic is the shipped
-- cwng_home.lua and cwng_catalog.lua.
package.path = table.concat({ "../?.lua", "./?.lua", package.path }, ";")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s",
            message, tostring(expected), tostring(actual)), 2)
    end
end

local inert
inert = setmetatable({}, {
    __index = function() return inert end,
    __call = function() return inert end,
})
local function class()
    local c = {}
    c.extend = function(base, o) o = o or {}; return setmetatable(o, { __index = base }) end
    return setmetatable(c, { __index = inert })
end

local ROOT = "/mnt/onboard/cwng-library"
local book_info, sidecars = {}, {}
local BookList = class()
BookList.getBookInfo = function(path) return book_info[path] or { been_opened = false } end
BookList.getBookStatus = function(path) -- as KOReader's BookList.getBookStatus
    local info = BookList.getBookInfo(path)
    return info.been_opened and info.status or "new"
end
local DocSettings = class()
local opens = {}
DocSettings.open = function(_, path)
    opens[path] = (opens[path] or 0) + 1
    local data = sidecars[path] or {}
    return {
        readSetting = function(_, key) return data[key] end,
        isTrue = function(_, key) return data[key] == true end,
    }
end
local ReadHistory = { hist = {} }

local stubs = {
    ["libs/libkoreader-lfs"] = { attributes = function() return "file" end },
    ["ui/network/manager"] = {},
    ["apps/filemanager/filemanagerutil"] = {
        genStatusButtonsRow = function() return {} end,
        genBookInformationButton = function() return { enabled = true } end,
        genBookDescriptionButton = function() return { enabled = false } end,
    },
    ["ui/widget/booklist"] = BookList,
    ["docsettings"] = DocSettings,
    ["readhistory"] = ReadHistory,
}
for _, name in ipairs({ "ui/widget/verticalgroup", "ui/widget/horizontalgroup", "ui/widget/menu",
        "ui/widget/button", "ui/widget/buttondialog", "ui/widget/titlebar", "ui/widget/linewidget",
        "ui/widget/inputdialog", "ui/widget/infomessage" }) do
    stubs[name] = class()
end
for name, module in pairs(stubs) do package.loaded[name] = module end
for _, name in ipairs({ "ui/bidi", "ffi/blitbuffer", "device", "document/documentregistry",
        "ui/geometry", "ui/size", "ui/uimanager", "apps/filemanager/filemanagerutil",
        "libs/libkoreader-lfs", "logger", "util", "ffi/util" }) do
    package.loaded[name] = package.loaded[name] or inert
end

-- Any other KOReader module the home screen pulls in is an inert stand-in.
table.insert(package.searchers or package.loaders, function(name)
    if name:match("^cwng_") then return nil end
    return function() return inert end
end)

local Home = require("cwng_home")

local function book(id, title, read_status)
    return { book_id = id, title = title, path = ROOT .. "/" .. title .. ".epub", read_status = read_status }
end

local function reading(entries)
    local home = { entries = function() return entries end,
                   plugin = { getLibraryRoot = function() return ROOT end,
                              getBooksFolder = function() return ROOT end } }
    local out = {}
    for i, e in ipairs(Home.readingNow(home)) do out[i] = e.title end
    return table.concat(out, "|")
end

local function testResetBookLeavesReadingAndAReadBookStays()
    local reset = book(1, "Reset", "unread")
    local read_here = book(2, "Read here", "unread")
    local no_footer = book(3, "No footer", "unread")
    local deleted = book(4, "Deleted", "unread")
    ReadHistory.hist = { { file = reset.path }, { file = read_here.path }, { file = no_footer.path },
                         { file = deleted.path } }
    -- KOReader's BookList says "reading" for all three opened books.
    book_info[reset.path] = { been_opened = true, status = "reading" }
    book_info[read_here.path] = { been_opened = true, status = "reading", percent_finished = 0.3 }
    book_info[no_footer.path] = { been_opened = true, status = "reading" }
    -- Reset left the sidecar without its summary; the others were opened and saved one.
    sidecars[reset.path] = { last_page = 12, docsettings_reset_done = true }
    sidecars[read_here.path] = { summary = { status = "reading" }, percent_finished = 0.3 }
    sidecars[no_footer.path] = { summary = { status = "reading" }, last_page = 42 }
    assertEqual(reading({ reset, read_here, no_footer, deleted }), "Read here|No footer",
        "a reset or deleted unread book leaves Reading; one read here stays, status bar or not")

    assertEqual(opens[read_here.path], 1, "one Reading build reads a sidecar once")

    reset.read_status = "reading"
    assertEqual(reading({ reset, read_here, no_footer, deleted }), "Reset|Read here|No footer",
        "a reset book the server says is being read stays")
end

-- #2530: the menu offers to download the books of the list on screen that are
-- not on the device yet, and only those.
local function testTheMenuDownloadsTheCloudBooksOfTheList()
    local dialog, asked, started
    package.loaded["ui/widget/buttondialog"].new = function(_, o) dialog = o return o end
    local cloud = { [ROOT .. "/B.epub"] = true, [ROOT .. "/C.epub"] = true }
    local plugin = { settings = { username = "ann" } }
    function plugin:libraryPlaceholdersIn(paths)
        asked = table.concat(paths, "|")
        local out = {}
        for _, p in ipairs(paths) do if cloud[p] then out[#out + 1] = { path = p } end end
        return out
    end
    function plugin:downloadLibraryBooks(books) started = #books end
    local home = setmetatable({ plugin = plugin, item_table = {
        { text = "A", path = ROOT .. "/A.epub", book = {} },
        { text = "Shelf", path = nil },
        { text = "B", path = ROOT .. "/B.epub", book = {} },
        { text = "C", path = ROOT .. "/C.epub", book = {} },
    } }, { __index = Home })
    home:showHomeMenu()
    assertEqual(asked, ROOT .. "/A.epub|" .. ROOT .. "/B.epub|" .. ROOT .. "/C.epub", "every book of the list is considered")
    local row = dialog.buttons[2][1]
    assertEqual(#dialog.buttons, 5, "a row is added for the two not on the device") -- its text is checked on KOReader
    row.callback()
    assertEqual(started, 2, "and downloaded together")
    cloud = {}
    home:showHomeMenu()
    assertEqual(#dialog.buttons, 4, "with nothing to download there is no row")
end

testResetBookLeavesReadingAndAReadBookStays()
testTheMenuDownloadsTheCloudBooksOfTheList()

local function testDescriptions()
    local dialog, reply, shown, local_text, timeout
    local manager = require("ui/uimanager")
    manager.scheduleIn = function(_, seconds, callback)
        assert(seconds <= 3)
        timeout = callback
    end
    manager.unschedule = function(_, callback)
        if timeout == callback then timeout = nil end
    end
    local online, calls, views = true, 0, 0
    stubs["ui/network/manager"].isConnected = function() return online end
    stubs["ui/widget/buttondialog"].new = function(_, o) dialog = o return o end
    BookList.hasBookBeenOpened = function() return false end
    local cache = { title = "Book" }
    local client = { get_book_description = function(_, user, password, device, id, book_id, callback)
        assertEqual(book_id, 42, "requested book")
        calls, reply = calls + 1, callback
    end }
    local custom, reached = nil, 0
    package.loaded["server_reach"] = { tryNow = function() reached = reached + 1 end }
    local info = {
        getCustomProp = function(prop) return prop == "description" and custom or nil end,
        extendProps = function(props) return { title = props.title, description = props.description } end,
        getDocProps = function() return { title = "Book", description = local_text } end,
        onShowBookDescription = function(_, text, file)
            assertEqual(file, "book.epub", "native fallback file")
            shown, views = text or local_text or "none", views + 1
        end,
        show = function(_, file, props)
            assertEqual(props.title, "Book", "keep title")
            shown, views = props.description, views + 1
        end,
    }
    local home = setmetatable({
        plugin = { settings = {}, newSyncClient = function() return client end },
        ui = { bookinfo = info, coverbrowser = { getBookInfo = function() return cache end } },
    }, { __index = Home })
    local function tap(index, downloaded)
        local before = calls
        home:onMenuHold{ path = "book.epub", book = {
            title = "Book", authors = {}, book_id = 42, downloaded = downloaded,
        } }
        assertEqual(calls, before, "no request on hold")
        local button = dialog.buttons[3][index]
        assert(button.enabled, "description enabled even with incomplete cover cache")
        shown = nil
        button.callback()
        button.callback()
        assertEqual(calls, before + (online and 1 or 0), "at most one request")
    end
    tap(2, false)
    reply(true, { description = "<p>海</p>" })
    assertEqual(shown, "<p>海</p>", "library description")
    local_text = "file"
    tap(1, true)
    reply(true, { description = "library" })
    assertEqual(shown, "library", "information prefers library")
    assertEqual(cache.description, nil, "cache unchanged")
    tap(2, true)
    reply(false, nil, "HTTP 404")
    assertEqual(shown, "file", "older server")
    online = false
    tap(1, true)
    assertEqual(shown, "file", "offline information")
    tap(2, true)
    assertEqual(shown, "file", "offline description")
    online = true
    tap(2, true)
    timeout()
    reply(true, { description = "late" })
    assertEqual(shown, "file", "timeout ignores late reply")
    local_text = nil
    tap(2, false)
    reply(true, {})
    assertEqual(shown, "none", "native empty state")
    assertEqual(views, 7, "double taps only open one view")
    assertEqual(reached, 7, "a tap asks at once, even during the pause after a failed sync")
    custom = "my own words"
    for index = 1, 2 do
        local before = calls
        home:onMenuHold{ path = "book.epub", book = { title = "Book", authors = {}, book_id = 42 } }
        dialog.buttons[3][index].callback()
        assertEqual(calls, before, "no request when the reader wrote their own")
        assertEqual(shown, custom, "a description written in KOReader is not replaced")
    end
    custom = nil

    -- A downloaded book without a description keeps the one it was shown.
    local kept, from_library, redrawn = {}, false, 0
    local Descriptions = require("cwng_descriptions")
    Descriptions.save = function(file, text) kept[#kept + 1] = file .. ": " .. text return true end
    Descriptions.isFromLibrary = function() return from_library end
    home.plugin.refreshLibraryViews = function(_, files) redrawn = redrawn + #files end
    tap(2, false)
    reply(true, { description = "library" })
    assertEqual(#kept, 0, "a cover needs none")
    tap(2, true)
    reply(true, { description = "library" })
    assertEqual(kept[1], "book.epub: library", "kept for KOReader's file browser")
    assertEqual(redrawn, 1, "which shows it at once")
    custom, from_library = "older text", true
    tap(2, true)
    reply(true, { description = "newer text" })
    assertEqual(shown, "newer text", "a kept description does not hide the library's newer one")
    custom = nil
    home:onMenuHold{ path = "local.epub", book = { book_id = -1, authors = {}, title = "Local" } }
    assertEqual(dialog.buttons[3][2].enabled, false, "local file keeps native button")
end

testDescriptions()
print("cwng_home_reading_test.lua: all tests passed")
