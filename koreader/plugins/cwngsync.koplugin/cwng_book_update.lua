--[[
Putting a newer copy of a downloaded book in place of the one on the device
(#2571), without moving the reader's place or losing track of their highlights.

KOReader stores both as XPointers such as /body/DocFragment[9]/body/p[4]: the
number counts the book's spine. The server writes a book's new title, tags and
cover into its file, and for a book that had no cover page that adds one at the
front, so every later document counts one higher in the new copy.
]]

local BookUpdate = {}

-- The spine of an EPUB as a list of file names, or nil for any other file.
function BookUpdate.spineOf(path)
    local ok_require, Archiver = pcall(require, "ffi/archiver")
    if not ok_require then return nil end
    local arc = Archiver.Reader:new()
    if not arc:open(path) then return nil end
    local ok, spine = pcall(function()
        -- The reader only finds an entry by name once it has walked past it.
        for _ in arc:iterate() do end -- luacheck: ignore
        local container = arc:extractToMemory("META-INF/container.xml")
        local package_path = container and container:match("full%-path%s*=%s*[\"']([^\"']+)[\"']")
        local package = package_path and arc:extractToMemory(package_path)
        return package and BookUpdate.parseSpine(package)
    end)
    pcall(arc.close, arc)
    return ok and spine or nil
end

local function attribute(tag, name)
    return tag:match("%s" .. name .. "%s*=%s*\"([^\"]*)\"") or tag:match("%s" .. name .. "%s*=%s*'([^']*)'")
end

function BookUpdate.parseSpine(package)
    package = package:gsub("<!%-%-.-%-%->", "")
    local names, spine = {}, {}
    for tag in package:gmatch("<[%w_%-]*:?item%s[^>]*>") do
        local id = attribute(tag, "id")
        if id then names[id] = attribute(tag, "href") end
    end
    for tag in package:gmatch("<[%w_%-]*:?itemref%s[^>]*>") do
        local name = names[attribute(tag, "idref") or ""]
        if name then spine[#spine + 1] = name end
    end
    return #spine > 0 and spine or nil
end

-- How much higher the documents of `old` count in `new`, or nil when they are
-- not the same documents in the same order. Only the first one may differ: it
-- is the cover page, which the server adds, replaces or removes.
function BookUpdate.shift(old, new)
    if not old or not new then return nil end
    local same = 0
    while same < #old and same < #new and old[#old - same] == new[#new - same] do
        same = same + 1
    end
    if same == 0 or #old - same > 1 or #new - same > 1 then return nil end
    return #new - #old
end

function BookUpdate.movePointer(pointer, by)
    if type(pointer) ~= "string" then return pointer end
    return (pointer:gsub("^(/body/DocFragment%[)(%d+)(%])", function(before, n, after)
        return before .. math.max(1, tonumber(n) + by) .. after
    end))
end

local function filled(value)
    return type(value) == "table" and next(value) ~= nil
end

-- Whether the reader marked or wrote anything in this copy. The last two are
-- how KOReader kept it before it was next opened by a version from 2024.
function BookUpdate.hasNotes(data)
    return filled(data.annotations) or filled(data.highlight) or filled(data.bookmarks)
end

-- Whether every position in this sidecar can be moved: not those of a table
-- of contents or hidden pages made by hand, nor of the older note format.
function BookUpdate.canMove(data)
    return not (filled(data.handmade_toc) or filled(data.handmade_flows)
        or filled(data.highlight) or filled(data.bookmarks))
end

-- Adjust what the sidecar of a replaced copy says about positions. `id_of`
-- gives the id a highlight has gone by until now: it is worked out from the
-- old file's digest, so it is written down here, or every highlight would
-- look deleted and made again to the server.
function BookUpdate.carryOver(data, by, id_of)
    -- The title and author shown for a closed book; KOReader reads them from
    -- the file again when they are missing.
    data.doc_props = nil
    data.last_xpointer = BookUpdate.movePointer(data.last_xpointer, by)
    for _, item in ipairs(data.annotations or {}) do
        if not item.cwng_id and not item.cwng_native_id and (item.text or item.note) then
            item.cwng_native_id = id_of(item)
        end
        for _, field in ipairs({ "page", "pos0", "pos1" }) do
            item[field] = BookUpdate.movePointer(item[field], by)
        end
    end
end

return BookUpdate
