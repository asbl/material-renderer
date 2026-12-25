-- Jede Zeile der Markdown-Liste ist eine Zelle, in Leserichtung angeordnet.
local function length(value, key, allow_em)
  local amount, unit = value:match("^(%d+[.,]?%d*)(%a+)$")
  if not amount or (unit ~= "mm" and unit ~= "cm" and unit ~= "pt" and not (allow_em and unit == "em")) then
    error(key .. " braucht einen Abstand in mm, cm oder pt" .. (allow_em and " oder em." or "."))
  end
  return amount:gsub(",", ".") .. unit
end

local function latex_grid(items, columns, horizontal, vertical, padding, flexible)
  local spec = "p{\\dimexpr(\\linewidth-" .. horizontal .. "*" .. (columns - 1) .. "-" .. padding .. "*2)/"
    .. columns .. "\\relax}"
  local specs = {}
  for i = 1, columns do
    specs[i] = spec
  end
  local edge = "@{\\hspace{" .. padding .. "}}"
  local lines = {"\\par\\noindent\\begin{tabular}{" .. edge
    .. table.concat(specs, "@{\\hspace{" .. horizontal .. "}}") .. edge .. "}"}
  if flexible then
    lines[1] = "\\begin{tabularx}{\\linewidth}{" .. string.rep("X", columns) .. "}"
  end
  local row = {}
  for i, item in ipairs(items) do
    row[#row + 1] = pandoc.write(pandoc.Pandoc(item), "latex"):gsub("%s+$", "")
    if i % columns == 0 or i == #items then
      while flexible and #row < columns do row[#row + 1] = "" end
      lines[#lines + 1] = table.concat(row, " & ") .. (i < #items and " \\\\[" .. vertical .. "]" or "")
      row = {}
    end
  end
  lines[#lines + 1] = flexible and "\\end{tabularx}" or "\\end{tabular}\\par"
  return pandoc.RawBlock("latex", table.concat(lines, "\n"))
end

local function assignment_grid(element)
  local custom = element.attributes.breiten
  local alignment = element.attributes.ausrichtung
  local widths = {}
  if custom or alignment then
    if FORMAT ~= "typst" then error("Aufgabenraster: breiten und ausrichtung erfordern Typst.") end
    if alignment and alignment ~= "mitte" then error("Aufgabenraster: ausrichtung muss mitte sein.") end
  end
  if custom then
    for spec in (custom .. ","):gmatch("(.-),") do
      local value = spec:match("^%s*(.-)%s*$")
      local amount = tonumber(value:match("^(%d+%.?%d*)%a+$"))
      if not amount or amount <= 0 then error("Aufgabenraster: ungültige Spaltenbreite.") end
      widths[#widths + 1] = value:match("^%d+%.?%d*fr$") or length(value, "breiten")
    end
  end
  local columns = tonumber(element.attributes.spalten or (custom and #widths) or "2")
  if custom and #widths ~= columns then error("Aufgabenraster: Anzahl der Breiten passt nicht zu spalten.") end
  if not columns or columns % 1 ~= 0 or columns < 1 or columns > 12 then
    error("Aufgabenraster: spalten muss eine ganze Zahl zwischen 1 und 12 sein.")
  end
  local list = element.content[1]
  if #element.content ~= 1 or list.t ~= "BulletList" then
    error("Aufgabenraster: Eine Markdown-Aufzählung mit einer Zelle pro Listeneintrag angeben.")
  end
  local horizontal = length(element.attributes.spaltenabstand or "2mm", "Aufgabenraster: spaltenabstand")
  local vertical = length(element.attributes.zeilenabstand or "2mm", "Aufgabenraster: zeilenabstand")
  local padding = length(element.attributes.seitenabstand or "0pt", "Aufgabenraster: seitenabstand")
  if FORMAT == "latex" or FORMAT == "beamer" then
    return latex_grid(list.content, columns, horizontal, vertical, padding, element.attributes.layout == 'tabularx')
  end
  if FORMAT == "typst" then
    local specs = custom and (table.concat(widths, ", ") .. ", ") or string.rep("1fr, ", columns)
    local opening = padding == "0pt" and "" or ("#pad(x: " .. padding .. ")[\n")
    local blocks = pandoc.Blocks({pandoc.RawBlock("typst", opening .. "#grid(columns: (" .. specs
      .. "), column-gutter: " .. horizontal .. ", row-gutter: " .. vertical .. ","
      .. (alignment and " align: horizon," or ""))})
    for _, item in ipairs(list.content) do
      blocks:insert(pandoc.RawBlock("typst", "["))
      blocks:extend(item)
      blocks:insert(pandoc.RawBlock("typst", "],"))
    end
    blocks:insert(pandoc.RawBlock("typst", padding == "0pt" and ")" or ")\n]"))
    return blocks
  end
  if FORMAT:match("html") then
    element.attributes.style = "display:grid;grid-template-columns:repeat(" .. columns .. ",minmax(0,1fr));gap:"
      .. vertical .. " " .. horizontal .. ";padding-inline:" .. padding
    local cells = pandoc.Blocks()
    for _, item in ipairs(list.content) do
      cells:insert(pandoc.Div(item))
    end
    element.content = cells
    return element
  end
end

local function typst_wrapper(opening, content, closing)
  local blocks = pandoc.Blocks({pandoc.RawBlock("typst", opening)})
  blocks:extend(content)
  blocks:insert(pandoc.RawBlock("typst", closing))
  return blocks
end

local STARS = 'text(font: "DejaVu Sans", fill: rgb("#303030"))[★]'
local CAN_DO = 'text(font: "DejaVu Sans", fill: rgb("#1e6b45"))[☺]'
local PRACTICE = 'text(font: "DejaVu Sans", fill: rgb("#b32632"))[☹]'

local function typography(options)
  local rules = {}
  for _, setting in ipairs({
    {"blockabstand", "#set block(spacing: %s)", true},
    {"absatzabstand", "#set par(spacing: %s)", true},
    {"zeilenabstand", "#set par(leading: %s)", true},
    {"schriftgroesse", "#set text(size: %s)", false},
    {"formelgroesse", "#show math.equation: set text(size: %s)", false},
  }) do
    local key, format, allow_em = table.unpack(setting)
    if options[key] ~= nil then
      local value = length(pandoc.utils.stringify(options[key]), key, allow_em)
      rules[#rules + 1] = format:format(value)
    end
  end
  if #rules > 0 then
    return pandoc.RawBlock("typst", table.concat(rules, "\n"))
  end
end

-- `diagnose-makros: true` im Frontmatter überlässt die Gestaltung der Diagnose-Blöcke
-- der Vorlage (diagnose_kompetenz, diagnose_uebung, diagnose_legende).
local template_macros = false

local function read_meta(meta)
  template_macros = meta["diagnose-makros"] == true
end

local function value_table(element, multiples)
  local grid = element.content[1]
  if #element.content ~= 1 or grid.t ~= 'Table' or #grid.head.rows ~= 1 or #grid.foot.rows > 0 or #grid.caption.long > 0 then
    error('Markdown-Tabelle mit einer Kopfzeile erwartet.')
  end
  local opening
  if multiples then
    if #grid.colspecs ~= 4 then error('Vielfachentabelle: vier Spalten erwartet.') end
    local height = length(element.attributes.zeilenhoehe or '7mm', 'Vielfachentabelle: zeilenhoehe')
    opening = '#grid(columns: (0.65fr, 1.2fr, 1.65fr, 2fr), rows: ' .. height .. ', align: center + horizon,'
  else
    local first = length(element.attributes.kopfbreite or '15mm', 'Wertetabelle: kopfbreite')
    local width = length(element.attributes.breite or '12mm', 'Wertetabelle: breite')
    opening = '#table(columns: (' .. first .. ', ' .. string.rep(width .. ', ', #grid.colspecs - 1) .. '), align: center,'
  end
  local blocks = pandoc.Blocks({pandoc.RawBlock('typst', opening)})
  local function row_cells(row, header)
    if #row.cells ~= #grid.colspecs then error('Einfache Tabellenzeilen erwartet.') end
    for _, cell in ipairs(row.cells) do
      if cell.row_span ~= 1 or cell.col_span ~= 1 then error('Verbundene Zellen sind nicht unterstützt.') end
      blocks:insert(pandoc.RawBlock('typst', header and '[#strong[' or '['))
      blocks:extend(cell.contents)
      blocks:insert(pandoc.RawBlock('typst', header and ']],' or '],'))
    end
  end
  row_cells(grid.head.rows[1], multiples)
  if multiples then blocks:insert(pandoc.RawBlock('typst', 'grid.hline(stroke: 0.6pt + rule-gray),')) end
  for _, body in ipairs(grid.bodies) do
    if #body.head > 0 then error('Zwischenüberschriften sind nicht unterstützt.') end
    for _, row in ipairs(body.body) do row_cells(row, false) end
  end
  blocks:insert(pandoc.RawBlock('typst', ')'))
  return blocks
end

local diagram_layout = [=[#[
#let sg-s = 0.7pt
#let sg-feld(body) = block(width: 100%, inset: (x: 6pt, y: 5pt), spacing: 0pt, text(size: 9.5pt, body))
#let sg-schleife(kopf, rumpf) = block(width: 100%, spacing: 0pt, stack(
  sg-feld(kopf),
  grid(columns: (18pt, 1fr), [], block(width: 100%, stroke: (top: sg-s, left: sg-s), spacing: 0pt, rumpf)),
))
#let sg-wenn(bedingung, ja, nein) = block(width: 100%, spacing: 0pt, stack(
  block(width: 100%, height: 40pt, spacing: 0pt, {
    place(line(start: (0%, 0%), end: (50%, 100%), stroke: 0.5pt))
    place(line(start: (100%, 0%), end: (50%, 100%), stroke: 0.5pt))
    place(top + center, dy: 4pt, box(width: 62%, align(center, text(size: 8.5pt, bedingung))))
    place(bottom + left, dx: 5pt, dy: -3pt, text(size: 8.5pt)[ja])
    place(bottom + right, dx: -5pt, dy: -3pt, text(size: 8.5pt)[nein])
  }),
  grid(columns: (1fr, 1fr), stroke: (top: sg-s), grid.vline(x: 1, stroke: sg-s), ja, nein),
))
]=]

local function diagram_sequence(blocks, first)
  local parts = {}
  for index = first, #blocks do
    local item = blocks[index]
    local expression
    if item.t == 'Para' or item.t == 'Plain' then
      local text = pandoc.write(pandoc.Pandoc({item}), 'typst'):gsub('%s+$', '')
      expression = 'sg-feld[' .. text .. ']'
    elseif item.t == 'Div' and item.classes:includes('solange') then
      if not item.content[1] then error('Schleifenkopf fehlt.') end
      expression = 'sg-schleife([' .. pandoc.write(pandoc.Pandoc({item.content[1]}), 'typst'):gsub('%s+$', '')
        .. '], ' .. diagram_sequence(item.content, 2) .. ')'
    elseif item.t == 'Div' and item.classes:includes('wenn') then
      local condition, yes, no = table.unpack(item.content)
      if #item.content ~= 3 or yes.t ~= 'Div' or no.t ~= 'Div'
        or not yes.classes:includes('ja') or not no.classes:includes('nein') then
        error('Verzweigung: Bedingung, .ja und .nein erwartet.')
      end
      expression = 'sg-wenn([' .. pandoc.write(pandoc.Pandoc({condition}), 'typst'):gsub('%s+$', '')
        .. '], ' .. diagram_sequence(yes.content, 1) .. ', ' .. diagram_sequence(no.content, 1) .. ')'
    else
      error('Struktogramm: Absatz, .solange oder .wenn erwartet.')
    end
    if #parts > 0 then
      expression = 'block(width: 100%, stroke: (top: sg-s), spacing: 0pt, ' .. expression .. ')'
    end
    parts[#parts + 1] = expression
  end
  if #parts == 0 then return 'sg-feld[#align(center)[–]]' end
  if #parts == 1 then return parts[1] end
  return 'stack(' .. table.concat(parts, ', ') .. ')'
end
local function support_table(element)
  local grid = element.content[1]
  if #element.content ~= 1 or grid.t ~= 'Table' or #grid.head.rows ~= 1 or #grid.foot.rows > 0
    or #grid.colspecs < 2 or #grid.caption.long > 0 then error('Einfache Fördertabelle erwartet.') end
  local lines = {'\\begin{tabularx}{\\linewidth}{|' .. string.rep('c|', #grid.colspecs - 1) .. 'X|}\\hline'}
  local function add_row(row, prefix)
    local cells = {}
    for _, cell in ipairs(row.cells) do
      if cell.row_span ~= 1 or cell.col_span ~= 1 then error('Einfache Tabellenzellen erwartet.') end
      cells[#cells + 1] = pandoc.write(pandoc.Pandoc(cell.contents), 'latex'):gsub('%s+$', '')
    end
    lines[#lines + 1] = prefix .. table.concat(cells, ' & ') .. '\\\\\\hline'
  end
  add_row(grid.head.rows[1], '\\kopf ')
  for _, body in ipairs(grid.bodies) do
    if #body.head > 0 then error('Einfache Tabellenzeilen erwartet.') end
    for _, row in ipairs(body.body) do add_row(row, '') end
  end
  lines[#lines + 1] = '\\end{tabularx}'
  return pandoc.RawBlock('latex', table.concat(lines, '\n'))
end

local function layout_div(element)
  local classes = element.classes
  if FORMAT == 'latex' and classes:includes('foerdertabelle') then return support_table(element) end
  if FORMAT == 'latex' and classes:includes('selbstcheck') then
    local questions, answers = table.unpack(element.content)
    if #element.content ~= 2 or questions.t ~= 'Div' or answers.t ~= 'Div'
      or not questions.classes:includes('fragen') or not answers.classes:includes('ergebnisse') then
      error('Selbstcheck: .fragen und .ergebnisse erwartet.')
    end
    local function latex(div)
      return pandoc.write(pandoc.Pandoc(div.content), 'latex'):gsub('%s+$', '')
    end
    return pandoc.RawBlock('latex', '\\selbstcheck{' .. latex(questions) .. '}{' .. latex(answers) .. '}')
  end
  if FORMAT == 'typst' then
    if classes:includes('kurzloesungen') then
      local left, right = table.unpack(element.content)
      if #element.content ~= 2 or left.t ~= 'Div' or right.t ~= 'Div'
        or not left.classes:includes('spalte') or not right.classes:includes('spalte') then
        error('Kurzlösungen: zwei Blöcke der Klasse .spalte erwartet.')
      end
      local content = pandoc.Blocks({typography(element.attributes)})
      content:insert(pandoc.RawBlock('typst', [=[#set text(fill: rgb("#333333"))
#set align(left)
#set par(spacing: 0.85em, hanging-indent: 0.9em)
#show strong: set text(fill: rgb("#1b2036"))
#grid(columns: (1fr, 1fr), column-gutter: 14pt, []=]))
      content:extend(left.content)
      content:insert(pandoc.RawBlock('typst', '], ['))
      content:extend(right.content)
      return typst_wrapper([=[#v(1fr)
#align(center, rotate(180deg, reflow: true, block(width: 100%, inset: (top: 4pt), stroke: (top: 0.4pt + rgb("#9a9a9a")))[ ]=], content, '])\n]))')
    end
    if classes:includes('struktogramm') then
      return pandoc.RawBlock('typst', diagram_layout .. '#block(width: 100%, stroke: sg-s, '
        .. diagram_sequence(element.content, 1) .. ')]')
    end
    if classes:includes('vielfachentabelle') then return value_table(element, true) end
    if classes:includes('wertetabelle') then return value_table(element, false) end
    if classes:includes('kontext') then return typst_wrapper('#kontext[', element.content, ']') end
    if classes:includes('bildausschnitt') then
      local height = length(element.attributes.hoehe or '', 'Bildausschnitt: hoehe')
      return typst_wrapper('#block(width: 100%, height: ' .. height .. ', clip: true)[#place(center + horizon)[', element.content, ']]')
    end
    if classes:includes('loesungstitel') then
      return typst_wrapper('#block(above: 2mm, below: 3mm, text(fill: rgb("#1565c0"), weight: "bold")[', element.content, '])')
    end
  end
  if classes:includes("aufgabenraster") then
    return assignment_grid(element)
  end
  if classes:includes("satzwechsel") then
    if #element.content ~= 0 then
      error("Satzwechsel: Der Block muss leer sein.")
    end
    if FORMAT == 'latex' and element.attributes.schriftgroesse == 'normal' then
      return pandoc.RawBlock('latex', '\\normalsize')
    end
    return FORMAT == "typst" and typography(element.attributes) or {}
  end
  if classes:includes("kompetenz") then
    local level = tonumber(element.attributes.stufe)
    if not level or level % 1 ~= 0 or level < 1 or level > 3 then
      error("Kompetenz: stufe muss 1, 2 oder 3 sein.")
    end
    if FORMAT == "typst" then
      if template_macros then
        return typst_wrapper("#diagnose_kompetenz(" .. level .. ")[", element.content, "]")
      end
      return typst_wrapper(
        '#block(width: 100%, above: 3pt, below: 2pt, fill: rgb("#e6f1ea"), radius: 1mm, inset: (x: 1.2mm, y: 0.8mm))[\n'
          .. '#set par(leading: 0.65em)\n#grid(columns: (11mm, 1fr, auto), gutter: 1mm, align: horizon, '
          .. STARS .. ' * ' .. level .. ', text(fill: rgb("#14452f"))[',
        element.content,
        '], box[#' .. CAN_DO .. ' ○ #h(2.5mm) #' .. PRACTICE .. ' ○])]'
      )
    end
    local blocks = pandoc.Blocks({pandoc.Para({pandoc.Strong({pandoc.Str("Stufe"), pandoc.Space(), pandoc.Str(tostring(level))})})})
    blocks:extend(element.content)
    blocks:insert(pandoc.Para({
      pandoc.Math("InlineMath", "\\square"), pandoc.Space(), pandoc.Str("Kann ich ·"),
      pandoc.Space(), pandoc.Math("InlineMath", "\\square"), pandoc.Space(), pandoc.Str("Übe ich noch"),
    }))
    return blocks
  end
  if classes:includes("uebungshinweis") then
    if FORMAT == "typst" then
      if template_macros then
        return typst_wrapper("#diagnose_uebung[", element.content, "]")
      end
      -- Der Hinweis steht rechts auf der Grundlinie der Überschrift. Der Null-Höhen-Block
      -- mit `place` verkürzt den Satzfluss nicht; `sticky` hält ihn beim folgenden Inhalt.
      return typst_wrapper(
        '#block(width: 100%, height: 0pt, above: 0pt, below: 0pt, sticky: true)[\n'
          .. '#place(bottom + right, dy: -10pt)[Üben:',
        element.content,
        ']]'
      )
    end
    local blocks = pandoc.Blocks({pandoc.Para({pandoc.Strong("Üben:")})})
    blocks:extend(element.content)
    return blocks
  end
  if classes:includes("kompetenz-legende") then
    if FORMAT == "typst" then
      if template_macros then
        return pandoc.RawBlock("typst", "#diagnose_legende()")
      end
      return pandoc.RawBlock("typst",
        '#block(width: 100%, fill: rgb("#faeeee"), radius: 1.5mm, inset: (x: 3mm, y: 2mm), below: 6pt)[\n'
          .. '#set par(leading: 0.65em)\n#let stern = ' .. STARS .. '\n'
          .. '#(stern * 1) Grundkompetenz #h(3mm) #(stern * 2) Weiter #h(3mm) #(stern * 3) Knifflig #h(1fr) #'
          .. CAN_DO .. ' Kann ich #h(3mm) #' .. PRACTICE .. ' Übe ich noch\n]'
      )
    end
    return pandoc.Para({pandoc.Str("1 Grundkompetenz · 2 Weiter · 3 Knifflig · Kann ich · Übe ich noch")})
  end
end

local function layout_document(document)
  if FORMAT == "latex" and document.meta.namenszeile == false then
    document.blocks:insert(1, pandoc.RawBlock("latex", "\\ifdefined\\loesungsdokument\\loesungsdokument\\fi"))
    return document
  end
  if FORMAT == "typst" then
    local block = typography(document.meta)
    if block then
      document.blocks:insert(1, block)
      return document
    end
  end
end

return {{Meta = read_meta}, {Div = layout_div}, {Pandoc = layout_document}}
