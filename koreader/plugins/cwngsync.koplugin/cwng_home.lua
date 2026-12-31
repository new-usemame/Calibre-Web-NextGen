--[[
The CWNG home: what a reader sees in place of the file browser once the
library is on. Tabs for the books being read, the newest additions, shelves,
authors and series; search across every book, downloaded or not; tap a cover
to open it (a cloud book downloads first, see cwng_library_runtime.lua); hold
it to mark it read or see its details.

Drawn with KOReader's own book list, as the Cover browser's grid when that
plugin is on. What it lists comes from cwng_catalog.lua over the library
manifest, so a library of thousands browses without opening a single file.
]]

local BD = require("ui/bidi")
local Blitbuffer = require("ffi/blitbuffer")
local BookList = require("ui/widget/booklist")
local Button = require("ui/widget/button")
local ButtonDialog = require("ui/widget/buttondialog")
local Catalog = require("cwng_catalog")
local Descriptions = require("cwng_descriptions")
local Device = require("device")
local DocSettings = require("docsettings")
local DocumentRegistry = require("document/documentregistry")
local Font = require("ui/font")
local FrameContainer = require("ui/widget/container/framecontainer")
local Geom = require("ui/geometry")
local HorizontalGroup = require("ui/widget/horizontalgroup")
local IconButton = require("ui/widget/iconbutton")
local InfoMessage = require("ui/widget/infomessage")
local InputDialog = require("ui/widget/inputdialog")
local LineWidget = require("ui/widget/linewidget")
local Menu = require("ui/widget/menu")
local ReadHistory = require("readhistory")
local RenderImage = require("ui/renderimage")
local Size = require("ui/size")
local TextWidget = require("ui/widget/textwidget")
local TitleBar = require("ui/widget/titlebar")
local UIManager = require("ui/uimanager")
local VerticalGroup = require("ui/widget/verticalgroup")
local Library = require("cwng_library")
local filemanagerutil = require("apps/filemanager/filemanagerutil")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local util = require("util")
local T = require("ffi/util").template
local _ = require("cwng_l10n")
local N_ = _.ngettext
local Screen = Device.screen

local TABS = {
    { id = "reading", text = _("Reading") },
    { id = "recent", text = _("Recent") },
    { id = "shelf", text = _("Shelves") },
    { id = "author", text = _("Authors") },
    { id = "series", text = _("Series") },
}

-- The title bar with the tab row under it. Menu takes it as its title bar,
-- so it answers the few calls Menu and the Cover browser make on one.
local Header = VerticalGroup:extend{
    align = "left",
    width = nil,
    title_bar = nil,
    active = nil,
    on_tab = nil,
    show_parent = nil,
}

function Header:init()
    self.tab_row = HorizontalGroup:new{}
    self:buildTabs()
    self[1] = self.title_bar
    self[2] = self.tab_row
    self[3] = LineWidget:new{
        background = Blitbuffer.COLOR_GRAY,
        dimen = Geom:new{ w = self.width, h = Size.line.medium },
    }
    self.dimen = Geom:new{ x = 0, y = 0, w = self.width, h = self:getSize().h }
end

function Header:buildTabs()
    self.tab_row:clear()
    self.tab_buttons = {}
    local tab_w = math.floor(self.width / #TABS)
    for i, tab in ipairs(TABS) do
        local active = tab.id == self.active
        local button = Button:new{
            text = tab.text,
            width = i == #TABS and self.width - tab_w * (#TABS - 1) or tab_w,
            bordersize = 0,
            text_font_size = 18,
            text_font_bold = active,
            callback = function() self.on_tab(tab.id) end,
            show_parent = self.show_parent,
        }
        self.tab_buttons[i] = button
        table.insert(self.tab_row, VerticalGroup:new{
            button,
            LineWidget:new{
                background = active and Blitbuffer.COLOR_BLACK or Blitbuffer.COLOR_WHITE,
                dimen = Geom:new{ w = button:getSize().w, h = Size.line.thick * 2 },
            },
        })
    end
    self.tab_row:resetLayout()
    self:resetLayout()
end

function Header:setActive(id)
    if id ~= self.active then
        self.active = id
        self:buildTabs()
    end
end

function Header:getHeight() return self.dimen.h end
function Header:setTitle(title, no_refresh) self.title_bar:setTitle(title, no_refresh) end
function Header:setSubTitle(subtitle, no_refresh) self.title_bar:setSubTitle(subtitle, no_refresh) end
function Header:setLeftIcon(icon) self.title_bar:setLeftIcon(icon) end

-- KOReader asks for this only after the rows below are in place, and leaves the
-- title bar out on Kindles with a keyboard, which have keys for it.
function Header:generateVerticalLayout() return {} end

-- The header's rows for a directional pad: the icons, then the tabs. With few
-- keys Right opens an item's menu, so everything is one below the other.
function Header:focusRows(few_keys)
    local icons = { self.title_bar.left_button, self.search_button, self.title_bar.right_button }
    if not few_keys then return { icons, self.tab_buttons } end
    local rows = {}
    for _, row in ipairs({ icons, self.tab_buttons }) do
        for _, button in ipairs(row) do rows[#rows + 1] = { button } end
    end
    return rows
end

local cover_modules
local function coverModules()
    if cover_modules == nil then
        local ok_menu, CoverMenu = pcall(require, "covermenu")
        local ok_mosaic, MosaicMenu = pcall(require, "mosaicmenu")
        local ok_info, BookInfoManager = pcall(require, "bookinfomanager")
        cover_modules = ok_menu and ok_mosaic and ok_info
            and { CoverMenu = CoverMenu, MosaicMenu = MosaicMenu, BookInfoManager = BookInfoManager }
            or false
    end
    return cover_modules or nil
end

-- Menu on the left, search and a way out on the right. KOReader's title bar
-- has room for one icon on each side, so both right ones are placed here.
local function titleBar(home, width)
    local size = Screen:scaleBySize(G_defaults:readSetting("DGENERIC_ICON_SIZE") or 40)
    local padding = Screen:scaleBySize(5)
    local bar = TitleBar:new{
        width = width,
        fullscreen = true,
        align = "center",
        title = _("Library"),
        subtitle = "",
        title_top_padding = Screen:scaleBySize(6),
        title_h_padding = Size.padding.large + size + padding,
        button_padding = padding,
        left_icon = "appbar.menu",
        left_icon_size_ratio = 1,
        left_icon_tap_callback = function() home:showHomeMenu() end,
        show_parent = home,
    }
    local function button(icon, place, callback)
        local icon_button = IconButton:new{
            icon = icon,
            width = size,
            height = size,
            padding = padding,
            padding_left = 2 * padding,
            padding_bottom = size,
            overlap_offset = { width - place * (size + 3 * padding), 0 },
            callback = callback,
            show_parent = home,
        }
        table.insert(bar, icon_button)
        return icon_button
    end
    bar.has_right_icon = true
    bar.right_button = button("close", 1, function() home:browseFiles() end)
    return bar, button("appbar.search", 2, function() home:askSearch() end)
end

local Home = BookList:extend{
    name = "cwng_home",
    is_borderless = true,
    is_popout = false,
    covers_fullscreen = true,
    plugin = nil,
    ui = nil,
}

-- The home on screen, if any; there is one file browser and one home.
Home.current = nil

function Home:init()
    self.stack = {}
    self.downloaded_only = self.plugin.settings.home_downloaded_only == true
    local width = Screen:getWidth()
    local title_bar, search_button = titleBar(self, width)
    self.header = Header:new{
        width = width,
        show_parent = self,
        on_tab = function(id) self:showTab(id) end,
        title_bar = title_bar,
        search_button = search_button,
    }
    self.custom_title_bar = self.header
    BookList.init(self)
    if Device:hasKeys() then self.key_events.ShowFirstTab = { { "Home" } } end
    -- Menu enables its back arrow while `paths` is not empty.
    self.paths = self.stack
    self.fold = Catalog.memoize(Catalog.makeFold(util.stringLower))
    self:loadCatalog()
    self:showTab(self:defaultTab())
end

-- Book files in the library folder the library does not track (see
-- Catalog.localEntries). Only those are looked at closely.
-- Whether a file is one of the library's placeholders, by its own marker.
-- Cached by size and date: a zip is opened once per file version.
local placeholder_cache = {}
local function isPlaceholderFile(plugin, path, attributes)
    local key = path .. "|" .. tostring(attributes.size) .. "|" .. tostring(attributes.modification)
    local cached = placeholder_cache[key]
    if cached == nil then
        cached = plugin.readPlaceholderId(path) ~= nil
        placeholder_cache[key] = cached
    end
    return cached
end

-- Book files in the library folder that the library does not track: deliveries,
-- books that left the chosen shelves, copies made over USB. (Another account's
-- books are moved out of the folder when the account changes.) A stray placeholder
-- (say, one an interrupted sync left) is not a book the reader has.
-- `only_ours`: the folder is the reader's own, so only books the server named
-- belong to the library.
local function untrackedFiles(plugin, root, tracked, only_ours)
    local files = {}
    local ok, iterator, dir = pcall(lfs.dir, root)
    if not ok then return files end
    for name in iterator, dir do
        local path = root .. "/" .. name
        if not tracked[path] and name:sub(1, 1) ~= "." and not name:find("%.part$")
                and (not only_ours or Library.isOurName(name))
                and DocumentRegistry:hasProvider(path) then
            local attributes = lfs.attributes(path)
            if attributes and attributes.mode == "file" and not isPlaceholderFile(plugin, path, attributes) then
                files[#files + 1] = { name = name, path = path, mtime = attributes.modification }
            end
        end
    end
    table.sort(files, function(a, b) return a.name < b.name end)
    return files
end

local function cachedMetadata(path)
    local modules = coverModules()
    if not modules then return nil end
    local ok, info = pcall(modules.BookInfoManager.getBookInfo, modules.BookInfoManager, path, false)
    if not ok or type(info) ~= "table" or info.ignore_meta or type(info.title) ~= "string" then return nil end
    local authors
    if type(info.authors) == "string" and info.authors ~= "" then
        authors = {}
        for author in info.authors:gmatch("[^\n]+") do authors[#authors + 1] = author end
    end
    return { title = info.title, authors = authors }
end

function Home:loadCatalog()
    local state = self.plugin:getLibraryState()
    local root = self.plugin:getLibraryRoot()
    local books, shelves = self.plugin:libraryCatalog()
    local all = Catalog.entries(books or {}, state.books or {}, root)
    local present, tracked = {}, {}
    for _, entry in ipairs(all) do
        if entry.present then present[#present + 1] = entry end
    end
    -- Only what the library tracks. A file at a book's name that the sync would
    -- not take over (different bytes from the server's) is still the reader's
    -- book, so it is listed as one.
    for _, known in pairs(state.books or {}) do
        if known.path then tracked[known.path] = true end
    end
    local untracked = untrackedFiles(self.plugin, root, tracked)
    local books_folder = self.plugin:getBooksFolder()
    if books_folder ~= root then
        for _, file in ipairs(untrackedFiles(self.plugin, books_folder, tracked, true)) do
            untracked[#untracked + 1] = file
        end
    end
    for _, entry in ipairs(Catalog.localEntries(untracked, tracked, cachedMetadata)) do
        present[#present + 1] = entry
    end
    self.all_entries = present
    self.shelves = shelves or {}
end

function Home:entries()
    if self.downloaded_only then return Catalog.downloadedOnly(self.all_entries) end
    return self.all_entries
end

local function historyPaths(...)
    local paths = {}
    local folders = {}
    for _, folder in ipairs({ ... }) do folders[folder] = true end
    for _, item in ipairs(ReadHistory.hist or {}) do
        if type(item.file) == "string" and folders[item.file:match("^(.*)/")] then
            paths[#paths + 1] = item.file
        end
    end
    return paths
end

-- KOReader's own status for a book here, or nil when it has no progress here.
local function localStatus(path)
    if BookList.getBookInfo then
        local cached = BookList.getBookInfo(path)
        local info = {
            been_opened = cached.been_opened,
            status = cached.status,
            percent_finished = cached.percent_finished,
        }
        -- BookList says "reading" both for a book read here and for one that
        -- was Reset; only the sidecar tells them apart (#2732).
        if info.been_opened and info.status == "reading" then
            local ok, settings = pcall(DocSettings.open, DocSettings, path)
            if ok and settings then
                info.has_summary = settings:readSetting("summary") ~= nil
                info.reset = settings:isTrue("docsettings_reset_done")
            end
        end
        return Catalog.deviceStatus(info)
    end
    local status = BookList.getBookStatus(path)
    if status == "new" then return nil end
    return status
end

function Home:readingNow()
    -- localStatus may parse a sidecar, and continueReading asks about a book
    -- more than once, so each book is read once per build.
    local statuses = {}
    local function status(path)
        if statuses[path] == nil then statuses[path] = { localStatus(path) } end
        return statuses[path][1]
    end
    return Catalog.continueReading(self:entries(), historyPaths(self.plugin:getLibraryRoot(), self.plugin:getBooksFolder()),
        nil, status)
end

function Home:defaultTab()
    if #self:readingNow() > 0 then return "reading" end
    return "recent"
end

-- Covers come in all proportions. For a reader who wants the rows even, the grid
-- is handed each one stretched to the shape of a book, 2 by 3 (#3464). Only the
-- picture on screen changes. It may grow here, never shrink: KOReader reads a
-- book again when the cover it kept is smaller than the grid needs.
local function evenCover(info)
    local cover = info and info.cover_bb
    if not cover then return info end
    local w, h = cover:getWidth(), cover:getHeight()
    local half = math.ceil(math.max(w, h * 2 / 3) / 2)
    info.cover_bb = RenderImage:scaleBlitBuffer(cover, half * 2, half * 3)
    info.cover_w, info.cover_h = half * 2, half * 3
    return info
end

local function withEvenCovers(manager, draw, ...)
    local read = manager.getBookInfo
    manager.getBookInfo = function(this, path, get_cover)
        local info = read(this, path, get_cover)
        return get_cover and evenCover(info) or info
    end
    local ok, result = pcall(draw, ...)
    manager.getBookInfo = read
    if not ok then error(result, 0) end
    return result
end

function Home:buildGrid(modules)
    if not self.plugin.settings.even_covers then return modules.MosaicMenu._updateItemsBuildUI(self) end
    local selected = withEvenCovers(modules.BookInfoManager, modules.MosaicMenu._updateItemsBuildUI, self)
    -- A cover KOReader still has to read is drawn later, on its own.
    for _, line in ipairs(self.layout) do
        for _, item in ipairs(line) do
            local update = item.update
            if update then
                item.update = function(this) return withEvenCovers(modules.BookInfoManager, update, this) end
            end
        end
    end
    return selected
end

-- The book grid when the Cover browser is on, a plain list otherwise and for
-- the lists of shelves, authors and series.
function Home:useGrid(on)
    local modules = on and self.ui and self.ui.coverbrowser and coverModules()
    if modules then
        if not self.grid_ready then
            local settings = modules.BookInfoManager
            self.nb_cols_portrait = settings:getSetting("nb_cols_portrait") or 3
            self.nb_rows_portrait = settings:getSetting("nb_rows_portrait") or 3
            self.nb_cols_landscape = settings:getSetting("nb_cols_landscape") or 4
            self.nb_rows_landscape = settings:getSetting("nb_rows_landscape") or 2
            self._do_cover_images = true
            self._do_hint_opened = true
            self._do_center_partial_rows = false
            self.grid_ready = true
        end
        self.display_mode_type = "mosaic"
        self.updateItems = modules.CoverMenu.updateItems
        self._recalculateDimen = modules.MosaicMenu._recalculateDimen
        self._updateItemsBuildUI = function(menu)
            local selected = menu:buildGrid(modules)
            menu:labelCovers()
            return selected
        end
        self.used_covers = true
    else
        -- Back to the class's own (Menu's) list drawing.
        self.display_mode_type = nil
        self.updateItems = nil
        self._recalculateDimen = nil
        self._updateItemsBuildUI = nil
    end
end

-- The series and volume at the foot of a cover, over whatever the cover shows
-- there. It stays at the foot, beside our own cloud on a book still to download; only for KOReader's
-- reading marks, which run along the whole edge, it moves up. A long series name is cut, never the number.
local function paintSeries(item, bb, x, y, in_series)
    -- ZenOS draws the covers itself and keeps the one it painted here.
    local cover = item._zen_cover_frame or item[1] and item[1][1] and item[1][1][1]
    if not (cover and cover.dimen) then return end
    local book = item.entry.book
    local volume = Catalog.volume(book)
    -- The cloud, or ZenOS's own number, is in the other corner.
    local corner = (item._zen_series_label or not book.downloaded) and math.ceil(cover.dimen.w * 0.25) or 0
    if item._zen_series_label then
        if in_series then return end
        volume = nil
    end
    local face = Font:getFace("smallinfofont", 14)
    local padding = Size.padding.small
    local row = HorizontalGroup:new{}
    local named = not (in_series and volume)
    local number = volume and TextWidget:new{ text = named and " " .. volume or volume, face = face, bold = true }
    if named then
        local room = cover.dimen.w - corner - 2 * (padding + Size.border.thin) - (number and number:getSize().w or 0)
        table.insert(row, TextWidget:new{
            text = book.series, face = face, max_width = math.max(room, 1),
        })
    end
    if number then table.insert(row, number) end
    local label = FrameContainer:new{
        background = Blitbuffer.COLOR_WHITE,
        bordersize = Size.border.thin,
        padding = 0,
        padding_left = padding,
        padding_right = padding,
        row,
    }
    local size = label:getSize()
    local marks = 0
    -- ZenOS shows its reading marks at the top.
    if not item._zen_cover_frame and (item.been_opened or item.show_progress_bar) then
        marks = math.floor(math.min(item.width, item.height) / 8)
    end
    local left = BD.mirroredUILayout() and cover.dimen.x + cover.dimen.w - size.w or cover.dimen.x
    label:paintTo(bb, left, cover.dimen.y + cover.dimen.h - marks - size.h)
    label:free()
end

function Home:labelCovers()
    local in_series = self.view.group ~= nil and self.view.tab == "series"
    for _, line in ipairs(self.layout) do
        for _, item in ipairs(line) do
            if item.entry and item.entry.book and item.entry.book.series then
                local paint = item.paintTo
                item.paintTo = function(this, bb, x, y)
                    paint(this, bb, x, y)
                    paintSeries(this, bb, x, y, in_series)
                end
            end
        end
    end
end

-- For the plain list, where the title needs most of the line.
local function seriesShort(entry, in_series)
    if not entry.series then return nil end
    local volume = Catalog.volume(entry)
    if in_series and volume then return volume end
    local letters = util.splitToChars(entry.series)
    local name = #letters > 24 and table.concat(letters, "", 1, 23) .. "…" or entry.series
    return volume and name .. " " .. volume or name
end

local function bookItems(list, in_series)
    local items = {}
    for i, entry in ipairs(list) do
        items[i] = {
            text = entry.title, path = entry.path, is_file = true, book = entry,
            mandatory = seriesShort(entry, in_series),
        }
    end
    return items
end

local function groupItems(groups, kind)
    local items = {}
    for i, group in ipairs(groups) do
        items[i] = {
            text = group.name,
            sort_text = group.sort_name,
            mandatory = tostring(group.count),
            group = { kind = kind, key = group.key, name = group.name },
        }
    end
    return items
end

function Home:bookCount(n)
    if self.downloaded_only then
        return T(N_("1 downloaded book", "%1 downloaded books", n), n)
    end
    return T(N_("1 book", "%1 books", n), n)
end

local GROUP_COUNTS = {
    shelf = function(n) return T(N_("1 shelf", "%1 shelves", n), n) end,
    author = function(n) return T(N_("1 author", "%1 authors", n), n) end,
    series = function(n) return T(N_("1 series", "%1 series", n), n) end,
}

function Home:emptyText(view)
    if view.query then
        return T(_("No books match “%1”."), view.query)
    elseif self.downloaded_only and #self.all_entries > 0 then
        return _("No downloaded books here. Choose Show all books in the menu.")
    elseif #self.all_entries == 0 then
        return _("Your books appear here after the first sync.")
    elseif view.tab == "reading" then
        return _("Books you start reading appear here.")
    elseif view.tab == "shelf" then
        return _("Shelves you make in CWNG appear here.")
    elseif view.tab == "series" then
        return _("No books in a series.")
    end
    return _("Nothing here yet.")
end

function Home:viewContent(view)
    local entries = self:entries()
    if view.query then
        return "books", Catalog.search(entries, view.query, self.fold), T(_("“%1”"), view.query)
    elseif view.group then
        return "books", Catalog.members(entries, view.group.kind, view.group.key, self.fold), view.group.name
    elseif view.tab == "reading" then
        return "books", self:readingNow(), _("Library")
    elseif view.tab == "recent" then
        return "books", Catalog.recentlyAdded(entries), _("Library")
    end
    return "groups", Catalog.groups(entries, view.tab, self.shelves, self.fold), _("Library")
end

function Home:render(view, page)
    self.view = view
    -- Search results belong to no tab.
    self.header:setActive(not view.query and view.tab or nil)
    local kind, list, title = self:viewContent(view)
    local items, subtitle
    -- A message is read to the end: Menu cuts an item at one line unless it
    -- may shrink the font to fit it (a list of names keeps the user's choice).
    self.multilines_show_more_text = #list == 0 or nil
    if #list == 0 then
        self:useGrid(false)
        items = { { text = self:emptyText(view), dim = true } }
        subtitle = ""
    elseif kind == "books" then
        self:useGrid(true)
        items = bookItems(list, view.group ~= nil and view.tab == "series")
        subtitle = self:bookCount(#list)
    else
        self:useGrid(false)
        items = groupItems(list, view.tab)
        subtitle = GROUP_COUNTS[view.tab](#list)
    end
    self.header:setTitle(title, true)
    self.header:setSubTitle(subtitle, true)
    self.item_table = items
    self.search_index = nil
    self.itemnumber = nil
    self.page = page or 1
    self:updateItems(1)
end

-- Lets a directional pad reach the icons and tabs above the books (#3453).
function Home:addHeaderRows()
    if not Device:hasDPad() or not self.layout then return end
    local rows = self.header:focusRows(Device:hasFewKeys())
    local first = self.layout[1] and self.layout[1][1]
    if first == rows[1][1] then return end
    for i, row in ipairs(rows) do table.insert(self.layout, i, row) end
    self.selected.y = self.selected.y + #rows
end

-- The back arrow only when there is somewhere to go back to.
function Home:updatePageInfo(select_number)
    BookList.updatePageInfo(self, select_number)
    self.page_return_arrow:showHide(#self.stack > 0)
    self:addHeaderRows()
end

function Home:clearStack()
    for i = #self.stack, 1, -1 do self.stack[i] = nil end
end

function Home:push()
    table.insert(self.stack, { view = self.view, page = self.page })
end

function Home:showTab(id)
    self:clearStack()
    self:render({ tab = id })
end

function Home:onReturn()
    local previous = table.remove(self.stack)
    if previous then self:render(previous.view, previous.page) end
    return true
end

-- The Menu key.
function Home:onLeftButtonTap()
    self:showHomeMenu()
    return true
end

-- The Home key.
function Home:onShowFirstTab()
    self:showTab(self:defaultTab())
    return true
end

-- The Back key (on devices that have one) steps back; the home itself stays.
function Home:onClose()
    if #self.stack > 0 then return self:onReturn() end
    return true
end

-- A swipe down from the top brings KOReader's menu, as in the file browser.
function Home:onSwipe(arg, ges_ev)
    local direction = BD.flipDirectionIfMirroredUILayout(ges_ev.direction)
    if direction == "south" then
        if ges_ev.pos and ges_ev.pos.y <= self.header:getHeight() then
            self:showKOReaderMenu()
        end
        return true
    end
    -- KOReader's Menu:onSwipe returns nothing. Report the swipe as handled, or a
    -- plugin that wraps full-screen widgets (Simple UI) dispatches it a second
    -- time and every swipe turns two pages (#2730).
    BookList.onSwipe(self, arg, ges_ev)
    return true
end

function Home:refresh()
    self:loadCatalog()
    if self.view then self:render(self.view, self.page) end
end

function Home:setDownloadedOnly(on)
    self.downloaded_only = on
    self.plugin.settings.home_downloaded_only = on or nil
    self:clearStack()
    self:render({ tab = self.view and self.view.tab or "recent" })
end

-- "Go to letter" (tap the page number) follows the list's order: authors
-- by surname, accents ignored.
function Home:goToMenuItemMatching(search_string, goto_letter)
    if not goto_letter then
        return BookList.goToMenuItemMatching(self, search_string, goto_letter)
    end
    local prefix = self.fold(search_string)
    for i, item in ipairs(self.item_table) do
        if self.fold(item.sort_text or item.text):sub(1, #prefix) == prefix then
            self.itemnumber = i
            self:onGotoPage(self:getPageNumber(i))
            return
        end
    end
end

function Home:onMenuSelect(item)
    if item.group then
        self:push()
        self:render({ tab = self.view.tab, group = item.group })
    elseif item.path then
        self:openBook(item)
    end
    return true
end

function Home:openBook(item)
    if lfs.attributes(item.path, "mode") ~= "file" then
        if item.book and item.book.downloaded and self.plugin:booksFolderAway() then
            UIManager:show(InfoMessage:new{
                text = T(_("This book cannot be opened: %1."),
                    self.plugin.missingFolderText(self.plugin:getBooksFolder())),
            })
            return
        end
        UIManager:show(InfoMessage:new{
            text = _("This book is still being added to this device. Try again in a moment."),
            timeout = 3,
        })
        self.plugin:syncLibrary({ force = true })
        return
    end
    filemanagerutil.openFile(self.ui, item.path)
end

local function bookHeading(book)
    if not book then return "" end
    local lines = { book.title }
    if book.series then
        lines[2] = book.series .. (Catalog.volume(book) and " " .. Catalog.volume(book) or "")
    end
    if #book.authors > 0 then lines[#lines + 1] = table.concat(book.authors, ", ") end
    return table.concat(lines, "\n")
end

local function libraryDescription(plugin, book_id, show)
    if not require("ui/network/manager"):isConnected() then return show() end
    -- Turbo has its own longer timeout. Ignore a response after the fallback.
    local finished = false
    local function finish(ok, body)
        if finished then return end
        finished = true
        UIManager:unschedule(finish)
        local text = ok and type(body) == "table" and body.description
        show(type(text) == "string" and text:find("%S") and text or nil)
    end
    UIManager:scheduleIn(3, finish)
    local started = pcall(function()
        plugin:newSyncClient():get_book_description(plugin.settings.username,
            plugin.settings.password, Device.model, plugin.device_id, book_id, finish)
    end)
    if not started then finish() end
end

function Home:onMenuHold(item)
    if not item.path or lfs.attributes(item.path, "mode") ~= "file" then return true end
    local file = item.path
    local dialog
    local function close() UIManager:close(dialog) end
    local function closeAndRefresh()
        UIManager:close(dialog)
        self:refresh()
    end
    local book_props = self.ui.coverbrowser and self.ui.coverbrowser:getBookInfo(file)
    local doc_settings_or_file = file
    if BookList.hasBookBeenOpened(file) then
        doc_settings_or_file = BookList.getDocSettings(file)
    end
    local information = filemanagerutil.genBookInformationButton(doc_settings_or_file, book_props, close)
    local description = filemanagerutil.genBookDescriptionButton(file, book_props, close)
    local book_id = item.book and item.book.book_id
    -- Local-only catalog entries have negative IDs. Keep their native actions.
    if book_id and book_id > 0 then
        local tapped = false
        local function open(details)
            if tapped then return end
            tapped = true
            close()
            local function show(text)
                local info = self.ui.bookinfo
                text = text or (book_props and book_props.description)
                if not details then
                    return info:onShowBookDescription(text, file)
                end
                -- extendProps returns a fresh table. Never edit the cache.
                local props = info.extendProps(book_props or info:getDocProps(file))
                if not text and book_props then
                    text = info:getDocProps(file).description
                end
                props.description = text or props.description
                info:show(doc_settings_or_file, props)
            end
            -- A book already on the device gets the description it lacks, for
            -- KOReader's own file browser and for reading offline (#3232).
            local function showAndKeep(text)
                show(text)
                if text and item.book.downloaded and Descriptions.save(file, text) then
                    self.plugin:refreshLibraryViews({ file })
                end
            end
            -- A description the reader wrote in KOReader is the one to show.
            local own = self.ui.bookinfo.getCustomProp("description", file)
            if own and not Descriptions.isFromLibrary(file) then return show(own) end
            -- The reader asked: do not wait out the pause after a failed sync.
            require("server_reach").tryNow()
            libraryDescription(self.plugin, book_id, showAndKeep)
        end
        description.enabled = true
        description.callback = function() open(false) end
        information.callback = function() open(true) end
    end
    dialog = ButtonDialog:new{
        title = bookHeading(item.book),
        title_align = "center",
        buttons = {
            filemanagerutil.genStatusButtonsRow(doc_settings_or_file, closeAndRefresh),
            {},
            { information, description },
            {
                {
                    text = item.book and item.book.downloaded and _("Open") or _("Download and open"),
                    callback = function()
                        close()
                        self:openBook(item)
                    end,
                },
            },
        },
    }
    UIManager:show(dialog)
    return true
end

function Home:askSearch()
    local dialog
    dialog = InputDialog:new{
        title = _("Search your library"),
        input = self.last_query or "",
        input_hint = _("Title, author or series"),
        buttons = {
            {
                {
                    text = _("Cancel"),
                    id = "close",
                    callback = function() UIManager:close(dialog) end,
                },
                {
                    text = _("Search"),
                    is_enter_default = true,
                    callback = function()
                        local query = util.trim(dialog:getInputText() or "")
                        if query == "" then return end
                        UIManager:close(dialog)
                        self.last_query = query
                        if not (self.view and self.view.query) then self:push() end
                        self:render({ tab = self.view and self.view.tab or "recent", query = query })
                    end,
                },
            },
        },
    }
    UIManager:show(dialog)
    dialog:onShowKeyboard()
end

function Home:showKOReaderMenu()
    if self.ui and self.ui.menu and self.ui.menu.onShowMenu then
        self.ui.menu:onShowMenu()
    end
end

function Home:browseFiles()
    UIManager:close(self)
end

-- The books in the list on screen (a tab, shelf, author, series or search,
-- every page of it) that are not on this device yet (#2530).
function Home:cloudBooksShown()
    local paths = {}
    for _, item in ipairs(self.item_table or {}) do
        if item.book and item.path then paths[#paths + 1] = item.path end
    end
    return self.plugin:libraryPlaceholdersIn(paths)
end

function Home:showHomeMenu()
    local plugin = self.plugin
    local dialog
    local function close() UIManager:close(dialog) end
    local buttons = {
        { { text = _("Sync now"), callback = function()
            close()
            plugin:syncEverythingNow()
        end } },
        { { text = self.downloaded_only and _("Show all books") or _("Show only downloaded books"),
            callback = function()
                close()
                self:setDownloadedOnly(not self.downloaded_only)
            end } },
        { { text = _("Browse files"), callback = function()
            close()
            self:browseFiles()
        end } },
        { { text = _("KOReader menu"), callback = function()
            close()
            self:showKOReaderMenu()
        end } },
    }
    local cloud = self:cloudBooksShown()
    if #cloud > 0 then
        table.insert(buttons, 2, { {
            text = T(N_("Download 1 book from this list", "Download %1 books from this list", #cloud), #cloud),
            callback = function()
                close()
                plugin:downloadLibraryBooks(cloud)
            end,
        } })
    end
    dialog = ButtonDialog:new{
        title = T(_("CWNG library of %1"), plugin.settings.username or ""),
        title_align = "center",
        buttons = buttons,
    }
    UIManager:show(dialog)
end

-- A book is opening: the reader takes the screen, and the file browser this
-- home sits on closes too.
function Home:onShowingReader()
    UIManager:close(self)
end

function Home:onCloseWidget()
    if Home.current == self then Home.current = nil end
    local modules = self.used_covers and coverModules()
    if modules then
        modules.CoverMenu.onCloseWidget(self)
    else
        Menu.onCloseWidget(self)
    end
end

function Home.show(plugin)
    local current = Home.current
    if current then
        if current.ui == plugin.ui then
            current:refresh()
            return current
        end
        UIManager:close(current)
    end
    local ok, home = pcall(Home.new, Home, { plugin = plugin, ui = plugin.ui })
    if not ok then
        logger.warn("CWNGSync: could not show the library home", home)
        return nil
    end
    Home.current = home
    UIManager:show(home)
    return home
end

function Home.refreshShown()
    local home = Home.current
    if home then
        local ok, err = pcall(home.refresh, home)
        if not ok then logger.warn("CWNGSync: library home refresh failed", err) end
    end
end

-- A book sent from the website has just landed: say so, and show it first
-- in Recent unless the reader is busy browsing something else.
function Home.bookArrived(path)
    local home = Home.current
    if not home or type(path) ~= "string" then return end
    local title = Catalog.parseFilename(path:match("([^/]+)$") or path)
    local view = home.view
    if #home.stack == 0 and view and not view.query and (view.tab == "reading" or view.tab == "recent") then
        home:showTab("recent")
    end
    UIManager:show(InfoMessage:new{ text = T(_("New on this device: %1"), title), timeout = 4 })
end

function Home.closeFor(ui)
    local home = Home.current
    if home and home.ui == ui then UIManager:close(home) end
end

return Home
