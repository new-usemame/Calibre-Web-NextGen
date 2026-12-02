-- Plugin-local gettext. KOReader supplies the active locale, plural selector
-- and shared translations. The plugin's PO entries stay in its own catalogs.
local GetText = require("gettext")
if type(GetText) ~= "table" or type(GetText.translation) ~= "table" then
    return GetText
end

local escapes = {
    a = "\a", b = "\b", f = "\f", n = "\n", r = "\r", t = "\t", v = "\v",
    ['"'] = '"', ["\\"] = "\\",
}

local function unquote(value)
    local inner = assert(value:match('^"(.*)"$'))
    assert(not inner:gsub("\\.", ""):find('[\"\\%z]'))
    return (inner:gsub("\\(.)", function(c) return assert(escapes[c]) end))
end

local function parse(text)
    local entries, seen = {}, {}
    local entry, field, fuzzy = {}, nil, false
    local nplurals

    local function finish()
        if next(entry) then
            assert(entry.msgid)
            if entry.msgid_plural then
                assert(entry.msgid ~= "" and entry.msgid_plural ~= "" and entry[0] and nplurals)
                assert(not entry.msgstr)
            else
                assert(entry.msgstr and not entry[0])
            end
            if not entry.msgctxt then
                assert(not seen[entry.msgid])
                seen[entry.msgid] = true
                if entry.msgid == "" then
                    nplurals = tonumber(entry.msgstr:match("Plural%-Forms:%s*nplurals%s*=%s*(%d+)%s*;"))
                elseif not fuzzy then
                    entries[entry.msgid] = entry
                end
            end
        end
        entry, field, fuzzy = {}, nil, false
    end

    for raw in (text .. "\n"):gmatch("([^\n]*)\n") do
        local line = raw:match("^%s*(.-)%s*$")
        if line == "" then
            finish()
        elseif line:sub(1, 1) == "#" then
            if next(entry) then finish() end
            local flags = line:match("^#,(.*)")
            if flags and ("," .. flags:gsub("%s", "") .. ","):find(",fuzzy,", 1, true) then
                fuzzy = true
            end
        elseif line:sub(1, 1) == '"' then
            assert(field)
            entry[field] = entry[field] .. unquote(line)
        else
            local key, value = line:match("^(%S+)%s+(.+)$")
            if key == "msgctxt" or key == "msgid" then
                -- PO entries can follow one another without a blank line.
                if entry.msgid then finish() end
                assert(key == "msgid" or not entry.msgctxt)
            elseif key == "msgid_plural" then
                assert(entry.msgid and not entry.msgstr)
            elseif key == "msgstr" then
                assert(entry.msgid and not entry.msgid_plural)
            else
                key = tonumber(key and key:match("^msgstr%[(%d+)%]$"))
                assert(key and entry.msgid_plural and nplurals and key < nplurals)
            end
            assert(not entry[key])
            field = key
            entry[field] = unquote(value)
        end
    end
    finish()
    return entries
end

local function readCatalog(dir, lang)
    local file = io.open(dir .. "l10n/" .. lang .. "/cwngsync.po", "r")
    if not file then return end
    local ok, content = pcall(file.read, file, "*a")
    file:close()
    if ok and content and content ~= "" then
        return parse(content)
    end
end

local function loadCatalogs()
    local lang = GetText.current_lang
    if type(lang) ~= "string" or lang == "C" or not lang:match("^[%a][%w_%-]*$") then
        return {}
    end
    local dir = debug.getinfo(1, "S").source:match("^@(.*/)") or "./"
    local catalogs = {}
    local base = lang:match("^(%a+)[_%-]")
    for _, code in ipairs({ lang, base }) do
        local ok, catalog = pcall(readCatalog, dir, code)
        if ok and catalog then
            catalogs[#catalogs + 1] = catalog
        end
    end
    return catalogs
end

-- require() caches this module across main.lua, _meta.lua and their imports.
local ok, catalogs = pcall(loadCatalogs)
if not ok or #catalogs == 0 then
    return GetText
end

local function find(msgid, field, plural)
    for _, catalog in ipairs(catalogs) do
        local entry = catalog[msgid]
        if entry and (not plural or entry.msgid_plural == plural) then
            local value = entry[field]
            if field == "msgstr" then value = value or entry[0] end
            if value and value ~= "" then return value end
        end
    end
end

local M = setmetatable({}, {
    __call = function(_, msgid)
        local shared = GetText.translation[msgid]
        if type(shared) == "table" then shared = shared[0] end
        if type(shared) == "string" and shared ~= "" then
            return shared
        end
        return find(msgid, "msgstr") or GetText.wrapUntranslated(msgid)
    end,
})

function M.ngettext(msgid, plural, n)
    local index = GetText.getPlural(n)
    local shared = GetText.translation[msgid]
    if type(shared) == "table" and shared[index] and shared[index] ~= "" then
        return shared[index]
    end
    if type(shared) == "string" and shared ~= "" and n == 1 then
        return shared
    end
    return find(msgid, index, plural) or GetText.wrapUntranslated(n == 1 and msgid or plural)
end

return M
