package.path = "../?.lua;./?.lua;" .. package.path

local function equal(actual, expected, label)
    assert(actual == expected, ("%s\nexpected: %s\nactual: %s")
        :format(label, tostring(expected), tostring(actual)))
end

-- Match KOReader's string and zero-based plural lookups.
local function fakeGetText(lang)
    local G = {
        current_lang = lang,
        translation = {
            Cancel = "KOReader cancel",
            ["1 shelf"] = { [0] = "KOReader one", "KOReader few", "KOReader many" },
        },
        wrapUntranslated = function(text) return text end,
    }
    function G.getPlural(n)
        if n == 1 then return 0 end
        return n >= 2 and n <= 4 and 1 or 2
    end
    function G.ngettext(id, plural, n)
        local index = G.getPlural(n)
        return G.translation[id] and G.translation[id][index] or (index == 0 and id or plural)
    end
    return setmetatable(G, { __call = function(g, id)
        local value = g.translation[id]
        return (type(value) == "table" and value[0]) or value or id
    end })
end

local function withLocale(lang, fixtures, test)
    local core = fakeGetText(lang)
    package.loaded.gettext = core
    package.loaded.cwng_l10n = nil
    local open, reads = io.open, {}
    io.open = function(path, mode)
        local code = assert(path:match("l10n/([^/]+)/cwngsync%.po$"), path)
        reads[#reads + 1] = code
        local content = fixtures[code]
        if content == nil then return open(path, mode) end
        if content == false then return nil end
        return {
            read = function()
                if type(content) == "function" then return content() end
                return content
            end,
            close = function() end,
        }
    end
    local ok, err = pcall(test, core, reads)
    io.open = open
    if not ok then error(err, 0) end
end

withLocale("sk", {}, function(core, reads)
    local _ = require("cwng_l10n")
    equal(_("Sync now"), "Synchronizovať teraz", "Slovak menu label")
    equal(_("Cancel"), "KOReader cancel", "KOReader's shared singular wins")
    equal(_.ngettext("1 shelf", "%1 shelves", 3), "KOReader few", "KOReader's shared plural wins")
    equal(core("Sync now"), "Sync now", "plugin translations stay local to the plugin")
    equal(_.ngettext("1 book", "%1 books", 1), "%1 kniha", "Slovak singular")
    equal(_.ngettext("1 book", "%1 books", 3), "%1 knihy", "Slovak few")
    equal(_.ngettext("1 book", "%1 books", 8), "%1 kníh", "Slovak many")
    equal(_("Downloading %1…"), "Sťahujem %1…", "UTF-8 and placeholders survive")
    equal(_("Could not download %1.\n\n%2\n\nCheck that Wi-Fi is on and try again."),
        "%1 sa nepodarilo stiahnuť.\n\n%2\n\nSkontrolujte, či je zapnutá Wi-Fi, a skúste to znova.",
        "multiline PO values preserve escaped newlines")
    equal(require("cwng_l10n"), _, "the same module is reused")
    equal(#reads, 1, "loading twice does not reopen the catalog")
end)

local malformed = 'msgid "Sync now"\nmsgstr "unusable"\n\nmsgid "truncated"\nmsgstr "'
for _, regional in ipairs({ false, "", malformed }) do
    withLocale("cs_CZ", { cs_CZ = regional }, function()
        equal(require("cwng_l10n")("Sync now"), "Synchronizovat nyní",
            "an unavailable regional catalog falls back to Czech")
        equal(dofile("../_meta.lua").description,
            "Synchronizuje váš postup čtení s Calibre-Web NextGen a mezi vašimi zařízeními s KOReaderem.",
            "KOReader's metadata entry point uses the plugin catalog")
    end)
end

local regional = 'msgid "Sync now"\nmsgstr "Region"'
withLocale("cs_CZ", { cs_CZ = regional }, function()
    local _ = require("cwng_l10n")
    equal(_("Sync now"), "Region", "the region takes priority when available")
    equal(_("Reading"), "Čtu", "the base language fills regional gaps")
end)

for _, catalog in ipairs({ false, "", malformed, function() error("read failure") end }) do
    withLocale("de", { de = catalog }, function()
        equal(require("cwng_l10n")("Sync now"), "Sync now",
            "a missing, empty, malformed or unreadable catalog falls back to English")
    end)
end

withLocale("de", { de = [=[
msgid ""
msgstr "Plural-Forms: nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;\n"

msgid "Reading"
msgstr "Translated"

msgid "Sync now"
msgstr ""

#, lua-format, fuzzy
msgid "Downloading %1…"
msgstr "Unreviewed %1…"

#~ msgid "Obsolete"
#~ msgstr "Old"

msgid "1 book"
msgid_plural "%1 books"
msgstr[0] "Translated one"
msgstr[1] ""
]=] }, function()
    local _ = require("cwng_l10n")
    equal(_("Reading"), "Translated", "completed entries in a partial catalog work")
    equal(_("Sync now"), "Sync now", "an empty translation falls back")
    equal(_("Downloading %1…"), "Downloading %1…", "fuzzy entries fall back")
    equal(_("Obsolete"), "Obsolete", "obsolete entries fall back")
    equal(_.ngettext("1 book", "%1 books", 1), "Translated one", "a completed plural form works")
    equal(_.ngettext("1 book", "%1 books", 3), "%1 books", "an empty plural form falls back")
    equal(_.ngettext("1 book", "%1 books", 8), "%1 books", "an absent plural form falls back")
end)

package.loaded.cwng_l10n = nil
package.loaded.gettext = function(text) return text end
equal(require("cwng_l10n")("Sync now"), "Sync now", "function-only gettext works")

print("cwng_l10n_test.lua: all tests passed")
