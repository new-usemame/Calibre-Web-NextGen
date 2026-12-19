-- #2528: "Show my library" as a KOReader action, for gestures and for plugins
-- such as SimpleUI that offer actions as buttons. Runs main.lua's own code.

package.path = table.concat({ "./?.lua", "../?.lua", package.path }, ";")

local function assertEqual(actual, expected, message)
    if actual ~= expected then
        error(string.format("%s\nexpected: %s\nactual: %s", message, tostring(expected), tostring(actual)), 2)
    end
end

local actions, order, messages = {}, {}, {}
local FileManager = {}
local env = setmetatable({
    _ = function(text) return text end,
    Dispatcher = { registerAction = function(_, name, value)
        actions[name] = value
        order[#order + 1] = name
    end },
    UIManager = { show = function(_, widget) messages[#messages + 1] = widget.text end },
    InfoMessage = { new = function(_, o) return o end },
    require = function(name)
        assertEqual(name, "apps/filemanager/filemanager", "only the file browser is needed")
        return FileManager
    end,
}, { __index = _G })

local f = assert(io.open(assert(package.searchpath("main", package.path)), "r"))
local source = f:read("*a")
f:close()
local chunk = { "local CWNGSync = { name = 'cwngsync' }" }
for _, name in ipairs({ "onDispatcherRegisterActions", "onCWNGSyncShowLibrary", "hasActiveDocument" }) do
    local start = assert(source:find("function CWNGSync:" .. name .. "(", 1, true), name)
    chunk[#chunk + 1] = source:sub(start, assert(source:find("\nend\n", start, true)) + 4)
end
chunk[#chunk + 1] = "return CWNGSync"
local CWNGSync = assert(load(table.concat(chunk, "\n"), "main", "t", env))()

CWNGSync:onDispatcherRegisterActions()
for name, action in pairs(actions) do
    assertEqual(action.title:sub(1, 6), "CWNG: ", name .. " sorts with the others")
    assert(source:find("function CWNGSync:on" .. action.event .. "(", 1, true), name .. " has nothing to run")
end
assertEqual(actions.cwngsync_show_library.general, true, "offered with and without a book open")
for _, name in ipairs({ "cwngsync_sync_now", "cwngsync_push_progress", "cwngsync_pull_progress" }) do
    assert(actions[name], "a gesture already set to " .. name .. " keeps working")
end

local log = {}
local function plugin(ui, enabled)
    return setmetatable({ ui = ui,
        libraryEnabled = function() return enabled end,
        showLibrary = function(self) log[#log + 1] = self.ui.document and "shown over the book" or "shown" end,
    }, { __index = CWNGSync })
end

assertEqual(plugin({}, true):onCWNGSyncShowLibrary(), true, "handled in the file browser")
assertEqual(table.concat(log, ","), "shown", "the library opens")

log = {}
local reader = { document = {} }
function reader:onHome()
    log[#log + 1] = "book closed"
    self.document = nil
    FileManager.instance = { cwngsync = plugin({}, true) }
end
plugin(reader, true):onCWNGSyncShowLibrary()
assertEqual(table.concat(log, ","), "book closed,shown", "from a book, the new file browser shows it")

log, messages = {}, {}
reader = { document = {}, onHome = function() log[#log + 1] = "book closed" end }
assertEqual(plugin(reader, false):onCWNGSyncShowLibrary(), true, "handled with the library off")
assertEqual(#log, 0, "the book stays open when there is no library to show")
assertEqual(#messages, 1, "and the reader is told why")

print("show_library_action tests passed")
