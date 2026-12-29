--[[
Putting a newer copy of a downloaded book in place of the one on the device
(#2571), without moving the reader's place or losing track of their highlights.

KOReader stores both as XPointers such as /body/DocFragment[9]/body/p[4]: the
number counts the book's spine. The server writes a book's new title, tags and
cover into its file, and for a book that had no cover page that adds one at the
front, so every later document counts one higher in the new copy.
]]

local BookUpdate = {}

-- "OEBPS/content.opf" and "Text/a%20b.xhtml" -> "OEBPS/Text/a b.xhtml"
local function nameInArchive(package_path, href)
    href = href:gsub("#.*$", ""):gsub("&amp;", "&"):gsub("%%(%x%x)", function(hex) return string.char(tonumber(hex, 16)) end)
    local parts = {}
    for part in ((package_path:match("^(.*/)") or "") .. href):gmatch("[^/]+") do
        if part == ".." then parts[#parts] = nil elseif part ~= "." then parts[#parts + 1] = part end
    end
    return table.concat(parts, "/")
end

-- Characters older books name and KOReader's own decoder doesn't know.
local NAMED = { hellip = "…", ndash = "–", shy = "\194\173", bull = "•", trade = "™", oelig = "œ", OElig = "Œ", euro = "€",
    sbquo = "‚", bdquo = "„", ensp = "\226\128\130", emsp = "\226\128\131", thinsp = "\226\128\137" }
do  -- the Latin-1 ones, from U+00A1 on
    local code = 0xA1
    for name in ([[iexcl cent pound curren yen brvbar sect uml copy ordf laquo not - reg macr deg plusmn sup2 sup3 acute
        micro para middot cedil sup1 ordm raquo frac14 frac12 frac34 iquest Agrave Aacute Acirc Atilde Auml Aring AElig
        Ccedil Egrave Eacute Ecirc Euml Igrave Iacute Icirc Iuml ETH Ntilde Ograve Oacute Ocirc Otilde Ouml times Oslash
        Ugrave Uacute Ucirc Uuml Yacute THORN szlig agrave aacute acirc atilde auml aring aelig ccedil egrave eacute
        ecirc euml igrave iacute icirc iuml eth ntilde ograve oacute ocirc otilde ouml divide oslash ugrave uacute ucirc
        uuml yacute thorn yuml]]):gmatch("%S+") do
        if name ~= "-" then
            NAMED[name] = string.char(0xC0 + math.floor(code / 64), 0x80 + code % 64)
        end
        code = code + 1
    end
end

-- What a position counts in a document: the elements of its body and the text
-- between them. The server writes a book's files anew when it changes the
-- details in one, with another header, other quotes and entities spelled out,
-- so two copies are rarely the same byte for byte.
function BookUpdate.outline(text, decode)
    text = text:match("<[bB][oO][dD][yY][%s>].*") or text
    text = text:match("^(.*)</[bB][oO][dD][yY]%s*>") or text
    text = text:gsub("[\1\2]", ""):gsub("<!%-%-.-%-%->", "\1!\2"):gsub("<%?.-%?>", "\1?\2")
    text = text:gsub("<!%[CDATA%[(.-)%]%]>", function(raw)
        return (raw:gsub("&", "&amp;"):gsub("<", "&lt;"))
    end)
    text = text:gsub("<(/?)([^%s/>]+)([^>]*)>", function(closing, name, rest)
        name = name:lower()
        if closing == "" and rest:sub(-1) == "/" then return "\1" .. name .. "\2\1/" .. name .. "\2" end
        return "\1" .. closing .. name .. "\2"
    end)
    text = text:gsub("&(%w+);", NAMED)
    return (decode(text):gsub("%s+", " "))
end

-- The documents of an EPUB in reading order, each as its file name and a sum
-- of its outline, or nil for any other file or one that can't be read whole.
function BookUpdate.contentsOf(path)
    local ok_require, Archiver = pcall(require, "ffi/archiver")
    if not ok_require then return nil end
    local arc = Archiver.Reader:new()
    if not arc:open(path) then return nil end
    local ok, contents = pcall(function()
        local md5 = require("ffi/sha2").md5
        local decode = require("util").htmlEntitiesToUtf8
        -- The reader only finds an entry by name once it has walked past it.
        for _ in arc:iterate() do end -- luacheck: ignore
        local container = arc:extractToMemory("META-INF/container.xml")
        local package_path = container and container:match("full%-path%s*=%s*[\"']([^\"']+)[\"']")
        local package = package_path and arc:extractToMemory(package_path)
        local spine = package and BookUpdate.parseSpine(package)
        if not spine then return nil end
        local out = {}
        for i, name in ipairs(spine) do
            local text = arc:extractToMemory(nameInArchive(package_path, name))
            if not text then return nil end
            out[i] = { name = name, sum = md5(BookUpdate.outline(text, decode)) }
        end
        return out
    end)
    pcall(arc.close, arc)
    return ok and contents or nil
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

-- How much higher the documents of `old` count in `new`, or nil unless they
-- are the same documents, word for word, in the same order. Only the first
-- one may differ: it is the cover page, which the server adds, replaces or
-- removes. The second value says that `old` had a first one that is gone.
function BookUpdate.shift(old, new)
    if not old or not new then return nil end
    local same = 0
    while same < #old and same < #new and old[#old - same].name == new[#new - same].name
            and old[#old - same].sum == new[#new - same].sum do
        same = same + 1
    end
    if same == 0 or #old - same > 1 or #new - same > 1 then return nil end
    return #new - #old, #old > same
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

-- Whether every position in this sidecar can be followed into the new copy:
-- not a highlight on a cover page that is gone, and when the documents count
-- differently, not a table of contents or hidden pages made by hand, nor notes
-- in the older format.
function BookUpdate.canMove(data, by, first_gone)
    if first_gone then
        for _, item in ipairs(data.annotations or {}) do
            for _, field in ipairs({ "page", "pos0", "pos1" }) do
                if type(item[field]) == "string" and item[field]:find("^/body/DocFragment%[1%]") then return false end
            end
        end
        if filled(data.highlight) or filled(data.bookmarks) then return false end
    end
    return by == 0 or not (filled(data.handmade_toc) or filled(data.handmade_flows)
        or filled(data.highlight) or filled(data.bookmarks))
end

-- Adjust what the sidecar of a replaced copy says about positions. `id_of`
-- gives the id a highlight has gone by until now: it is worked out from the
-- old file's digest, so it is written down here, or every highlight would
-- look deleted and made again to the server. `copy` is the digest of the new
-- file, kept so that this is done once for it however often it is asked.
function BookUpdate.carryOver(data, by, id_of, copy)
    if data.cwng_updated_to == copy then return end
    data.cwng_updated_to = copy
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
