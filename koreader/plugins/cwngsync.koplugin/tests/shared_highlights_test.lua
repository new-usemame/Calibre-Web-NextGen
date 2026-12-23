-- Highlights shared between a reader's own devices (#3310), on the device that
-- made one: an edit or a deletion made on another device reaches it, and its
-- own older copy never undoes that edit.

package.path = table.concat({ "../?.lua", "./?.lua", package.path }, ";")
package.preload["json"] = function() return { encode = function(v) return tostring(v[2]) end } end
package.preload["ffi/sha2"] = function() return { md5 = function(s) return s end } end
package.preload["ui/event"] = function() return { new = function(_, n, a) return { name = n, args = a } end } end
package.preload["ui/uimanager"] = function() return { setDirty = function() end } end
local kobo_received
package.loaded["kobo_sqlite_provider"] = {
    available = function() return kobo_received ~= nil end,
    applyToDevice = function(list) kobo_received = list; return #list end,
}
local Native = require("koreader_annotations_provider")
local Foreign = require("cwng_foreign_annotations")

local function eq(actual, expected, message)
    if actual ~= expected then
        error(message .. "\nexpected: " .. tostring(expected) .. "\nactual: " .. tostring(actual), 2)
    end
end

local function reader(note)
    local ui = { rolling = {}, dialog = {}, handleEvent = function() end }
    ui.annotation = { annotations = { { datetime = "T1", page = "/p[1]", pos0 = "/p[1].0", pos1 = "/p[1].9",
        text = "Nine words", note = note, color = "yellow" } } }
    function ui.annotation:addItem(item) table.insert(self.annotations, item); return #self.annotations end
    ui.bookmark = { removeItemByIndex = function(_, i) table.remove(ui.annotation.annotations, i) end }
    ui.document = { isXPointerInDocument = function() return true end,
        getTextFromXPointers = function() return "Nine words" end }
    Native.setContext(ui, "digest")
    return ui, ui.annotation.annotations
end

local function server(fields)
    local row = { annotation_id = "koreader-T1", highlighted_text = "Nine words", note_text = "", color = "yellow",
        hidden = false, edited_elsewhere = false }
    for k, v in pairs(fields or {}) do row[k] = v end
    return row
end

local function says(portable, field)
    for _, name in ipairs(portable.unchanged or {}) do if name == field then return true end end
    return false
end

-- An edit made on another device arrives, and is not sent back as a change.
local _, items = reader("first")
Native.applyToDevice({ server({ note_text = "first" }) }, nil, {})
eq(says(Native.readAll()[1], "note_text"), true, "the note was not changed here")
eq(Native.applyToDevice({ server({ note_text = "second", color = "blue", edited_elsewhere = true }) }, nil, {}), 1, "one change")
eq(items[1].note, "second", "the edit arrives")
eq(items[1].color, "blue", "with its colour")
eq(says(Native.readAll()[1], "note_text"), true, "and is not this device's own change")

-- An edit made here wins over the server's older copy, and says so.
items[1].note = "third"
Native.applyToDevice({ server({ note_text = "second", color = "blue", edited_elsewhere = true }) }, nil, {})
eq(items[1].note, "third", "the edit made here stays")
eq(says(Native.readAll()[1], "note_text"), false, "and is sent as a change")

-- Edited elsewhere before this device had ever seen the server's copy.
_, items = reader("first")
Native.applyToDevice({ server({ note_text = "second", edited_elsewhere = true }) }, nil, {})
eq(items[1].note, "second", "the edit the server kept is drawn")

-- Deleted on another device.
_, items = reader()
Native.applyToDevice({ server({ hidden = true, edited_elsewhere = true }) }, nil, {})
eq(#items, 0, "gone here too")

-- A deletion the server cannot pin on a sharing device changes nothing.
_, items = reader()
Native.applyToDevice({ server({ hidden = true }) }, nil, {})
Native.applyToDevice({ server({ hidden = true, edited_elsewhere = nil }) }, nil, {})
eq(#items, 1, "the highlight made here stays")

-- Not sharing: nothing is remembered, and uploads are as before.
_, items = reader("first")
local plain = server({ note_text = "other" })
plain.edited_elsewhere = nil
Native.applyToDevice({ plain }, nil, {})
eq(items[1].note, "first", "a device that does not share keeps its own copy")
eq(Native.readAll()[1].unchanged, nil, "and its upload says nothing new")

-- KOReader on a Kobo: a shared highlight is drawn in KOReader, not written
-- into the stock reader's database.
_, items = reader()
kobo_received = {}
Native.applyToDevice({ { annotation_id = "web-1", shared = true, highlighted_text = "Nine words", color = "yellow",
    hidden = false, start_xpointer = "/p[2].0", end_xpointer = "/p[2].9", content_id = "uuid!!c1" } }, "uuid", {})
eq(#kobo_received, 0, "nothing for the stock reader")
eq(#items, 2, "drawn in KOReader")
kobo_received = nil

-- Sharing again after a time without: the ids are no longer another device's.
local saved = {}
local settings = { readSetting = function(_, k) return saved[k] end, saveSetting = function(_, k, v) saved[k] = v end }
local plugin = { settings = { server = "s", username = "u" }, device_id = "d" }
Foreign.remember(settings, plugin, { "web-1", "web-2" })
Foreign.forget(settings, plugin, { "web-1" })
eq(Foreign.proofs(settings, plugin)["web-1"], nil, "may be sent again")
eq(Foreign.proofs(settings, plugin)["web-2"], true, "the other stays another device's")

print("shared_highlights_test passed")
