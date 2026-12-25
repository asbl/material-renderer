-- Zweiseitige Lernkarten als Markdown-Shortcut.
--
--   ::: {.lernkarten titel="Mein Körper" pro_zeile="2" zeilen="4"}
--   - id | Kategorie | Vorderseite :: Rückseite
--   - ...
--   :::
--
-- Der Block erzeugt die Kartenzeilen und -blätter inklusive der gespiegelten
-- Rückseiten sowie der Seitenumbrüche. Für LaTeX werden die Makros kv/kr aus
-- sachkunde-header.tex verwendet; dort definiert \karte{id}{kategorie}{vorne}{hinten}
-- die beiden Seiten. Für Typst entsteht ein einfaches Raster mit den Vorderseiten.
local function attribute(el, name, default)
  local value = el.attributes[name]
  if value == nil or value == "" then
    return default
  end
  return value
end

local function whole_number(value, minimum, maximum)
  local number = tonumber(value)
  if number == nil or number % 1 ~= 0 or number < minimum or number > maximum then
    error("Lernkarten: " .. value .. " muss eine ganze Zahl zwischen " .. minimum .. " und " .. maximum .. " sein.")
  end
  return number
end

local function trim(value)
  return (value:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function latex_string(value)
  value = (value or ""):gsub("\\", "\\textbackslash{}")
  value = value:gsub("([%%${}_&#])", "\\%1")
  value = value:gsub("%^", "\\textasciicircum{}")
  value = value:gsub("~", "\\textasciitilde{}")
  return value
end

local function markdown(inlines)
  -- Pandoc maskt | in Markdown-Ausgabe als \|, damit es keine Tabellenspalte
  -- beginnt; fuer die Shortcut-Syntax brauchen wir das rohe Zeichen zurueck.
  local value = pandoc.write(pandoc.Pandoc({pandoc.Plain(inlines)}), "markdown")
  return trim((value:gsub("\\|", "|")))
end

local function latex(inlines)
  return trim(pandoc.write(pandoc.Pandoc({pandoc.Plain(inlines)}), "latex"))
end

local function split_once(value, delimiter)
  local left, right = value:match("^(.-)" .. delimiter .. "(.*)$")
  if left == nil then
    return value, nil
  end
  return trim(left), trim(right)
end

local function parse_card(item, index)
  local source = pandoc.write(pandoc.Pandoc(item), "markdown")
  source = trim((source:gsub("\\|", "|")))
  local id, rest = split_once(source, "%s|%s")
  local category, content
  if rest then
    category, content = split_once(rest, "%s|%s")
  end
  local front, back
  if content then
    front, back = split_once(content, "%s::%s")
  end
  if id == nil or category == nil or content == nil or front == nil or back == nil then
    error("Lernkarten: Karte " .. index .. " braucht die Form \"id | Kategorie | Vorderseite :: Rückseite\".")
  end
  if back == nil or id == "" or category == "" or front == "" or back == "" then
    error("Lernkarten: Karte " .. index .. " braucht id, Kategorie, Vorderseite und Rückseite.")
  end
  if not id:match("^[%w_]+$") then
    error("Lernkarten: Die Kennung " .. id .. " darf nur Buchstaben, Ziffern und _ enthalten.")
  end
  return {
    id = id,
    category = category,
    front = pandoc.read(front, "markdown").blocks,
    back = pandoc.read(back, "markdown").blocks,
  }
end

local function latex_card_lines(cards, per_row, side)
  local lines = {}
  for start = 1, #cards, per_row do
    local row = {}
    for position = start, math.min(start + per_row - 1, #cards) do
      local index = side == "front" and position or (start + math.min(start + per_row - 1, #cards) - position)
      local card = cards[index]
      table.insert(row, "\\k" .. (side == "front" and "v" or "r") .. "{" .. card.id .. "}")
    end
    table.insert(lines, "\\kartenzeile{" .. table.concat(row, "}{") .. "}")
  end
  return lines
end

local function latex_blocks(cards, per_row, rows)
  local blocks = {}
  for _, card in ipairs(cards) do
    local arguments = card.id .. "}{" .. latex_string(card.category) .. "}{"
      .. trim(pandoc.write(pandoc.Pandoc(card.front), "latex")) .. "}{"
      .. trim(pandoc.write(pandoc.Pandoc(card.back), "latex"))
    table.insert(blocks, pandoc.RawBlock("latex", "\\karte{" .. arguments .. "}"))
  end
  local page = 0
  for start = 1, #cards, per_row * rows do
    if page > 0 then
      table.insert(blocks, pandoc.RawBlock("latex", "\\newpage"))
    end
    local last = math.min(start + per_row * rows - 1, #cards)
    local page_cards = {}
    for index = start, last do
      table.insert(page_cards, cards[index])
    end
    table.insert(blocks, pandoc.RawBlock("latex", "\\begin{kartenblatt}"))
    for _, line in ipairs(latex_card_lines(page_cards, per_row, "front")) do
      table.insert(blocks, pandoc.RawBlock("latex", line))
    end
    table.insert(blocks, pandoc.RawBlock("latex", "\\end{kartenblatt}"))
    table.insert(blocks, pandoc.RawBlock("latex", "\\newpage"))
    table.insert(blocks, pandoc.RawBlock("latex", "\\begin{kartenblatt}"))
    for _, line in ipairs(latex_card_lines(page_cards, per_row, "back")) do
      table.insert(blocks, pandoc.RawBlock("latex", line))
    end
    table.insert(blocks, pandoc.RawBlock("latex", "\\end{kartenblatt}"))
    page = page + 1
  end
  return blocks
end

local function typst_blocks(cards, per_row)
  local blocks = {pandoc.RawBlock("typst", "#grid(columns: (" .. per_row .. "fr,), gutter: 4mm,")}
  for _, card in ipairs(cards) do
    table.insert(blocks, pandoc.RawBlock("typst", "[\n*" .. card.category .. "*\n" .. card.front_text .. "\n]"))
  end
  table.insert(blocks, pandoc.RawBlock("typst", ")"))
  return blocks
end

return function(el, target)
  if #el.content ~= 1 or el.content[1].t ~= "BulletList" then
    error("Lernkarten: Eine Markdown-Aufzählung mit einer Karte pro Eintrag angeben.")
  end
  local per_row = whole_number(attribute(el, "pro_zeile", "2"), 1, 6)
  local rows = whole_number(attribute(el, "zeilen", "4"), 1, 12)
  local cards = {}
  for index, item in ipairs(el.content[1].content) do
    table.insert(cards, parse_card(item, index))
  end
  if #cards == 0 then
    error("Lernkarten: Mindestens eine Karte angeben.")
  end
  if target == "latex" or target == "beamer" then
    return latex_blocks(cards, per_row, rows)
  end
  for _, card in ipairs(cards) do
    card.front_text = trim(pandoc.write(pandoc.Pandoc(card.front), "typst"))
  end
  return typst_blocks(cards, per_row)
end
