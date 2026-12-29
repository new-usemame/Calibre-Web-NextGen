--[[
KOReader knows a book's series and authors only after its cover has been on
screen. A list by series, KOReader's own or Bookshelf's, then misses most of a
freshly synced library until every page of it was looked at (#4 in the plugin's
own repository). This lets KOReader read the others too, a few at a time and
in the background, while the file browser is open.
]]

local UIManager = require("ui/uimanager")
local lfs = require("libs/libkoreader-lfs")

local BATCH = 20 -- books one background task reads
local LOOK = 200 -- books looked up in one step
local PAUSE = 2 -- seconds between steps

local BookIndex = {}
local current

local function indexer()
    local ok, manager = pcall(require, "bookinfomanager") -- the Cover browser's
    return ok and type(manager) == "table" and manager.extractInBackground and manager or nil
end

-- Reads what KOReader doesn't know yet of `paths`. Ends when `may_run` says so.
function BookIndex.start(paths, may_run)
    local manager = indexer()
    if not manager then return end
    local job = {}
    current = job
    local at = 0
    local function step()
        if current ~= job then return end
        if not may_run() then current = nil return end
        -- Someone is looking at covers: KOReader would drop those for ours.
        if not manager:isExtractingInBackground() then
            local files = {}
            local last = math.min(at + LOOK, #paths)
            while at < last and #files < BATCH do
                at = at + 1
                local path = paths[at]
                if not manager:getBookInfo(path, false) and lfs.attributes(path, "mode") == "file" then
                    files[#files + 1] = { filepath = path }
                end
            end
            if #files > 0 then manager:extractInBackground(files) end
            if at >= #paths then current = nil return end
        end
        UIManager:scheduleIn(PAUSE, step)
    end
    UIManager:scheduleIn(PAUSE, step)
end

return BookIndex
