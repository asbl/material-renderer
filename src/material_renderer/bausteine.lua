-- Quell-Syntax, die früher Roh-Typst im Material war. Der Filter läuft vor den
-- (eingefrorenen) Vorlagenfiltern, weil er zur Quelle gehört und nicht zum Design.
local UNITS = {mm = true, cm = true, pt = true, em = true}

local function length(value, key)
  local amount, unit = value:match('^(%d+%.?%d*)(%a+)$')
  if not amount or not UNITS[unit] then error(key .. ' braucht einen Abstand in mm, cm, pt oder em.') end
  return value
end

-- `[abstand -1.5mm]`: die Vorlagenfilter kennen nur nicht negative Abstände.
local function negative_space(para)
  local value = pandoc.utils.stringify(para):match('^%[[Aa]bstand%s+%-(%d+%.?%d*%a+)%]$')
  if value then return pandoc.RawBlock('typst', '#v(-' .. length(value, 'Abstand') .. ')') end
end

-- `[abstand füllend]` schiebt das Folgende an das Seitenende.
local function flexible_space(para)
  if pandoc.utils.stringify(para):match('^%[[Aa]bstand%s+füllend%]$') then
    return pandoc.RawBlock('typst', '#v(1fr)')
  end
end

-- Spalten sind Rechenschritte; unter der Kopfzeile liegt eine Linie.
local function step_table(element)
  if not element.classes:includes('schritttabelle') then return nil end
  local grid = element.content[1]
  if #element.content ~= 1 or grid.t ~= 'Table' or #grid.head.rows ~= 1 or #grid.foot.rows > 0 or #grid.caption.long > 0 then
    error('Schritttabelle: Markdown-Tabelle mit einer Kopfzeile erwartet.')
  end
  local steps = #grid.colspecs - 1
  local head = length(element.attributes.kopfbreite or '44mm', 'Schritttabelle: kopfbreite')
  local width = length(element.attributes.breite or '18mm', 'Schritttabelle: breite')
  local height = length(element.attributes.zeilenhoehe or '7.8mm', 'Schritttabelle: zeilenhoehe')
  local blocks = pandoc.Blocks({pandoc.RawBlock('typst', '#table(columns: (' .. head .. ',) + (' .. width .. ',) * ' .. steps
    .. ', align: (left + horizon,) + (center + horizon,) * ' .. steps
    .. ', stroke: none, inset: (x: 0.5pt, y: 4pt), rows: ' .. height .. ',')})
  local function add(row)
    for _, cell in ipairs(row.cells) do
      blocks:insert(pandoc.RawBlock('typst', '['))
      blocks:extend(cell.contents)
      blocks:insert(pandoc.RawBlock('typst', '],'))
    end
  end
  add(grid.head.rows[1])
  blocks:insert(pandoc.RawBlock('typst', 'table.hline(stroke: 0.6pt + luma(150)),'))
  for _, body in ipairs(grid.bodies) do
    for _, row in ipairs(body.body) do add(row) end
  end
  blocks:insert(pandoc.RawBlock('typst', ')'))
  return blocks
end

-- Schriftliche Rechnung: jedes Zeichen hat eine Spalte, `_` ist ein Antwortfeld.
local function place_value(block)
  if not block.classes:includes('stellenrechnung') then return nil end
  local lines, width = {}, 0
  for line in (block.text .. '\n'):gmatch('(.-)\n') do
    local cells = {}
    for _, code in utf8.codes(line) do cells[#cells + 1] = utf8.char(code) end
    lines[#lines + 1] = cells
    width = math.max(width, #cells)
  end
  if width < 1 or width > 40 then error('Stellenrechnung: 1 bis 40 Zeichen je Zeile erwartet.') end
  local out = {'#grid(columns: (5.2mm,) * ' .. width .. ', rows: 6.4mm, align: center + horizon,'}
  for _, cells in ipairs(lines) do
    local row = {}
    for i = 1, width do
      local c = cells[i] or ' '
      if c == ' ' then row[i] = '[]'
      elseif c == '_' then row[i] = 'box(width: 4.6mm, height: 5.6mm, fill: rgb("#eeeeee"))'
      elseif c == '-' then row[i] = '[−]'
      elseif c:match('^%d$') then row[i] = '[' .. c .. ']'
      elseif c == '+' or c == '=' or c == ',' or c == '.' or c == ':' or c == '·' then row[i] = '[#"' .. c .. '"]'
      else error('Stellenrechnung: Nur Ziffern, Rechenzeichen, _ und Leerzeichen sind erlaubt.') end
    end
    out[#out + 1] = table.concat(row, ', ') .. ','
  end
  for line in (block.attributes.linien or ''):gmatch('[^,]+') do
    local y, a, b = line:match('^%s*(%d+):(%d+)%-(%d+)%s*$')
    y, a, b = tonumber(y), tonumber(a), tonumber(b)
    if not y or y > #lines or a >= b or b > width then error('Stellenrechnung: Linie ' .. line .. ' braucht Zeile:von-bis.') end
    out[#out + 1] = 'grid.hline(y: ' .. y .. ', start: ' .. a .. ', end: ' .. b .. ', stroke: 0.6pt),'
  end
  out[#out + 1] = ')'
  return pandoc.RawBlock('typst', table.concat(out, '\n'))
end

-- `\platz[9mm]`: Antwortfeld in einer Formel, wie die gleichnamige LaTeX-Präambel.
local function blank_in_math(el)
  if not el.text:match('\\platz%f[^%a]') then return nil end
  el.text = el.text:gsub('\\platz%[(%d+%.?%d*)([a-z][a-z])%]', '\\text{MATERIALPLATZ%1%2}')
  el.text = el.text:gsub('\\platz%f[^%a]', '\\text{MATERIALPLATZ15mm}')
  local content = pandoc.write(pandoc.Pandoc({pandoc.Plain({el})}), 'typst')
  content = content:gsub('upright%("MATERIALPLATZ([%d%.]+%a%a)"%)',
    '#box(width: %1, height: 4.5mm, baseline: 0.9mm, fill: rgb("#eeeeee"))')
  return pandoc.RawInline('typst', (content:gsub('%s+$', '')))
end

-- `[Rechengitter 0.5cm | 7 | 11]` in einer Rasterzelle: die Vorlagenfilter lösen
-- Blockmarken in Listen nicht auf.
local function cell_grid(block)
  local size, rows, cols = pandoc.utils.stringify(block):match('^%[Rechengitter%s+(%d+%.?%d*%a+)%s*|%s*(%d+)%s*|%s*(%d+)%]$')
  if size then
    return pandoc.RawBlock('typst', '#answer_grid(cell_size: ' .. length(size, 'Rechengitter') .. ', rows: ' .. rows .. ', cols: ' .. cols .. ')')
  end
end

local function grid_cells(element)
  if element.classes:includes('aufgabenraster') then
    return element:walk({Para = cell_grid, Plain = cell_grid})
  end
end

-- Leere oder beschriftete Ziffernkarten zum Ausschneiden bzw. Ablesen.
local function digit_cards(element)
  if not element.classes:includes('ziffernkarten') then return nil end
  local cards = {}
  for digit in pandoc.utils.stringify(element):gmatch('%S+') do
    if not digit:match('^%d+$') then error('Ziffernkarten: nur Zahlen, durch Leerzeichen getrennt.') end
    cards[#cards + 1] = 'rect(width: 10mm, height: 12mm, radius: 1mm, stroke: 0.8pt, inset: 0pt, align(center + horizon, text(size: 18pt, weight: "bold")[' .. digit .. ']))'
  end
  if #cards < 1 or #cards > 12 then error('Ziffernkarten: 1 bis 12 Zahlen erwartet.') end
  return pandoc.RawBlock('typst', '#grid(columns: (10mm,) * ' .. #cards .. ', column-gutter: 3mm, ' .. table.concat(cards, ', ') .. ')')
end

-- Kleines Gruppenzeichen unten rechts auf der Seite.
local function version_mark(element)
  if not element.classes:includes('versionsmarke') then return nil end
  local mark = pandoc.utils.stringify(element)
  if not mark:match('^[%w]+$') then error('Versionsmarke: nur Buchstaben oder Ziffern.') end
  return pandoc.RawBlock('typst', '#place(bottom + right)[#text(size: 7pt, fill: rgb("#999999"))[' .. mark .. ']]')
end

-- Katalog: `[Zeichnung name | …]` und `::: {.baustein name="…"}`. Definitionen
-- liegen in `…/templates/zeichnungen/<name>.typst`; ohne Datei sind nur die
-- unten genannten Vorlagenfunktionen erlaubt. Argumente sind nur Texte und Zahlen.
local FROZEN = {kopf = true, quadratzahlen = true, kreuz = true, lizenz = true, sprungfelder = true}
local TEMPLATE = {vorlese = true, szene = true, dmkasten = true, urteile = true, aufgabenfolge = true,
  bewertung = true, lernzeile = true}
local LIST_ITEMS = {urteile = true}

local function definition(name)
  for dir in (os.getenv('MATERIAL_CATALOG_DIRS') or ''):gmatch('[^:]+') do
    local handle = io.open(dir .. '/' .. name .. '.typst', 'r')
    if handle then
      local code = handle:read('*a')
      handle:close()
      return code
    end
  end
  if TEMPLATE[name] then return '' end
  error('Baustein: ' .. name .. ' steht nicht im Zeichnungskatalog.')
end

local function value(text)
  if text == 'none' or text:match('^%d+$') then return text end
  return '"' .. text:gsub('\\', '\\\\'):gsub('"', '\\"') .. '"'
end

local function check_name(name)
  if not name or not name:match('^[a-z][a-z0-9-]*$') then error('Baustein: unzulässiger Name.') end
  return name
end

local function arguments(parts, named)
  local out = {}
  for _, part in ipairs(parts) do out[#out + 1] = value(part) end
  local keys = {}
  for key in pairs(named) do keys[#keys + 1] = key end
  table.sort(keys)
  for _, key in ipairs(keys) do out[#out + 1] = check_name(key) .. ': ' .. value(named[key]) end
  return table.concat(out, ', ')
end

local function split(text)
  local parts = {}
  for part in (text .. '|'):gmatch('(.-)|') do parts[#parts + 1] = (part:gsub('^%s+', ''):gsub('%s+$', '')) end
  return parts
end

local function drawing(para)
  local inner = pandoc.utils.stringify(para):match('^%[Zeichnung%s+(.-)%]$')
  if not inner then return nil end
  local parts = split(inner)
  local name = table.remove(parts, 1)
  if FROZEN[name] then return nil end
  local code = definition(check_name(name))
  -- Eine Datei ohne gleichnamige Funktion ist ein fertiger Abschnitt.
  if code ~= '' and not code:find('#let ' .. name .. '(', 1, true) then return pandoc.RawBlock('typst', code) end
  local positional, named = {}, {}
  for _, part in ipairs(parts) do
    local key, val = part:match('^([a-z]+)=(.*)$')
    if key then named[key] = val else positional[#positional + 1] = part end
  end
  return pandoc.RawBlock('typst', code .. '\n#' .. name .. '(' .. arguments(positional, named) .. ')')
end

local function component(element)
  if not element.classes:includes('baustein') then return nil end
  local name = check_name(element.attributes.name)
  local code = definition(name)
  local positional = element.attributes.werte and split(element.attributes.werte) or {}
  local named = {}
  for key, val in pairs(element.attributes) do
    if key ~= 'name' and key ~= 'werte' then named[key] = val end
  end
  local head = code .. '\n#' .. name .. '(' .. arguments(positional, named)
  local blocks = pandoc.Blocks({})
  if LIST_ITEMS[name] then
    local list = element.content[1]
    if #element.content ~= 1 or list.t ~= 'BulletList' then error('Baustein ' .. name .. ': eine Aufzählung erwartet.') end
    if head:sub(-1) ~= '(' then head = head .. ', ' end
    blocks:insert(pandoc.RawBlock('typst', head))
    for _, item in ipairs(list.content) do
      blocks:insert(pandoc.RawBlock('typst', '['))
      blocks:extend(item)
      blocks:insert(pandoc.RawBlock('typst', '],'))
    end
    blocks:insert(pandoc.RawBlock('typst', ')'))
  else
    blocks:insert(pandoc.RawBlock('typst', head .. ')['))
    blocks:extend(element.content)
    blocks:insert(pandoc.RawBlock('typst', ']'))
  end
  return blocks
end

-- Tabelle, deren leere Zellen graue Antwortfelder sind.
local function answer_table(element)
  if not element.classes:includes('antworttabelle') then return nil end
  local grid = element.content[1]
  if #element.content ~= 1 or grid.t ~= 'Table' or #grid.head.rows ~= 1 then error('Antworttabelle: Markdown-Tabelle erwartet.') end
  local count = #grid.colspecs
  local height = length(element.attributes.hoehe or '7mm', 'Antworttabelle: hoehe')
  local tracks = {}
  for width in (element.attributes.breiten or ''):gmatch('[^,%s]+') do
    if not width:match('^%d+%.?%d*fr$') then length(width, 'Antworttabelle: breiten') end
    tracks[#tracks + 1] = width
  end
  if #tracks == 0 then for i = 1, count do tracks[i] = '1fr' end end
  if #tracks ~= count then error('Antworttabelle: breiten passt nicht zur Spaltenzahl.') end
  local blocks = pandoc.Blocks({pandoc.RawBlock('typst', '#grid(columns: (' .. table.concat(tracks, ', ') .. ',), column-gutter: 2mm, row-gutter: 2mm, align: horizon,')})
  local function add(row)
    for _, cell in ipairs(row.cells) do
      if #cell.contents == 0 then
        blocks:insert(pandoc.RawBlock('typst', 'block(width: 100%, height: ' .. height .. ', fill: rgb("#eeeeee")),'))
      else
        blocks:insert(pandoc.RawBlock('typst', '['))
        blocks:extend(cell.contents)
        blocks:insert(pandoc.RawBlock('typst', '],'))
      end
    end
  end
  add(grid.head.rows[1])
  for _, body in ipairs(grid.bodies) do for _, row in ipairs(body.body) do add(row) end end
  blocks:insert(pandoc.RawBlock('typst', ')'))
  return blocks
end

local function paragraph(block)
  return negative_space(block) or drawing(block) or flexible_space(block)
end

local function div(element)
  return component(element) or answer_table(element) or step_table(element) or grid_cells(element) or digit_cards(element) or version_mark(element)
end

if FORMAT ~= 'typst' then return {} end
return {{Math = blank_in_math}, {Para = paragraph, Plain = paragraph, Div = div, CodeBlock = place_value}}
