--[[--
The library's description of a book whose file has none (#3232).

A downloaded book is the library's own file, byte for byte, so a description
written in the library is not in it. KOReader keeps its own book details beside
a book (custom_metadata.lua, what "Edit book metadata" writes); the description
goes there and the book file is never touched. MARK holds the text as this
plugin wrote it, which tells it from one the reader typed: theirs is never
replaced.
--]]
local DocSettings = require("docsettings")
local logger = require("logger")

local Descriptions = {}

local MARK = "cwng_description"

local function filled(text)
    return type(text) == "string" and text:find("%S") ~= nil
end

-- KOReader's own details for the book, or nil when it has none.
local function details(path)
    local file = DocSettings:findCustomMetadataFile(path)
    return file and DocSettings.openSettingsFile(file) or nil
end

local function customProps(settings)
    local custom = settings and settings:readSetting("custom_props")
    return type(custom) == "table" and custom or {}
end

local function isMarked(settings)
    local text = customProps(settings).description
    return text ~= nil and text == settings:readSetting(MARK)
end

-- What the file itself says. Not KOReader's cached details: those may still be
-- the ones of the cover this book replaced.
local function propsInFile(path)
    local registry = require("document/documentregistry")
    local document = registry:hasProvider(path) and registry:openDocument(path)
    if not document then return nil end
    local ok, props = pcall(function()
        -- KOReader's EPUB engine crashes when asked about a file it did not load.
        if document.loadDocument and not document:loadDocument(false) then return nil end
        return document:getProps()
    end)
    document:close()
    return ok and type(props) == "table" and props or nil
end

-- Whether the description KOReader shows for the book was put there by save().
function Descriptions.isFromLibrary(path)
    local ok, ours = pcall(function() return isMarked(details(path)) end)
    return ok and ours
end

-- Whether everything KOReader keeps in the book's own details came from save().
function Descriptions.isOnlyFromLibrary(path)
    local ok, ours = pcall(function()
        local settings = details(path)
        if not isMarked(settings) then return false end
        for key in pairs(customProps(settings)) do
            if key ~= "description" then return false end
        end
        return true
    end)
    return ok and ours
end

-- The file of a book was replaced by a newer one. KOReader shows the title and
-- author it noted beside its own details, not the file's, so they are noted
-- again; a description from the library gives way to the file's own.
function Descriptions.fileChanged(path)
    local ok, err = pcall(function()
        local settings = details(path)
        local original = settings and propsInFile(path)
        if not original then return end
        local custom = customProps(settings)
        if isMarked(settings) and filled(original.description) then
            custom.description = original.description
            settings:saveSetting("custom_props", custom)
            settings:saveSetting(MARK, custom.description)
        end
        settings:saveSetting("doc_props", original)
        settings:flushCustomMetadata(path)
    end)
    if not ok then logger.warn("CWNGSync: could not renew the book's details", path, err) end
end

-- Gives the book the library's description when it has none of its own.
-- `text` is the description, or a function that gets it, asked only when the
-- book needs one. Returns true when KOReader has something new to show.
function Descriptions.save(path, text)
    local ok, saved = pcall(function()
        local settings = details(path)
        local custom = customProps(settings)
        if custom.description ~= nil and not isMarked(settings) then return false end
        if type(text) ~= "function" and (not filled(text) or text == custom.description) then return false end
        local original = propsInFile(path)
        -- A file KOReader cannot read says nothing about what it lacks.
        if not original or filled(original.description) then return false end
        if type(text) == "function" then text = text() end
        if not filled(text) or text == custom.description then return false end
        settings = settings or DocSettings.openSettingsFile()
        custom.description = text
        settings:saveSetting("doc_props", original)
        settings:saveSetting("custom_props", custom)
        settings:saveSetting(MARK, text)
        return settings:flushCustomMetadata(path) == true
    end)
    if not ok then logger.warn("CWNGSync: could not keep the book's description", path, saved) end
    return ok and saved
end

return Descriptions
