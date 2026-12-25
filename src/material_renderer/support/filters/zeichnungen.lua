-- Katalog wiederverwendbarer Typst-Zeichnungen.
-- Die Funktionsdefinitionen liegen als versionierte .typst-Assets unter
-- ../templates/zeichnungen/; dieser Filter laedt sie bei Bedarf und uebersetzt
-- [Zeichnung name | argumente] in den passenden Typst-Aufruf.
local M = {}

local function directory()
  return pandoc.path.directory(PANDOC_SCRIPT_FILE)
end

function M.definition(name)
  if not name:match("^[%w_-]+$") then
    error("Zeichnung: Unzulaessiger Katalogname " .. name .. ".")
  end
  local path = directory() .. "/../templates/zeichnungen/" .. name .. ".typst"
  local handle = io.open(path, "r")
  -- Gleiche Reihenfolge wie template_roots.template_dirs: eingebaut, dann privat.
  local private = os.getenv("MATERIAL_PRIVATE_DIR") or "_local"
  if private == "" then private = "_local" end
  if not handle and not private:match("^/") and not ("/" .. private .. "/"):find("/../", 1, true) then
    handle = io.open(directory() .. "/../" .. private .. "/templates/zeichnungen/" .. name .. ".typst", "r")
  end
  if not handle then
    error("Zeichnung: Katalog " .. name .. " nicht gefunden (" .. path .. ").")
  end
  local content = handle:read("*a")
  handle:close()
  return content
end

local function split(value, separator)
  local parts = {}
  for part in (value .. separator):gmatch("(.-)" .. separator) do
    table.insert(parts, (part:gsub("^%s+", ""):gsub("%s+$", "")))
  end
  return parts
end

local function cells(values)
  local result = {}
  for value in values:gmatch("[^,]+") do
    table.insert(result, "[" .. value:gsub("^%s+", ""):gsub("%s+$", "") .. "]")
  end
  return table.concat(result, ", ")
end

local function numbers(values)
  local result = {}
  for value in values:gmatch("[^,]+") do
    table.insert(result, (value:gsub("^%s+", ""):gsub("%s+$", "")))
  end
  return table.concat(result, ",")
end

function M.call(argument)
  local parts = split(argument, "|")
  local name = table.remove(parts, 1)
  if name == "kopf" then
    local gruppe = parts[1] or "A"
    if parts[2] == "loesung" or parts[2] == "loesung=true" then
      return '#kopf("' .. gruppe .. '", loesung: true)'
    end
    return '#kopf("' .. gruppe .. '")'
  elseif name == "quadratzahlen" then
    local values = parts[1] or ""
    local solutions
    for _, part in ipairs(parts) do
      local found = part:match("^loesungen%s*=%s*(.+)$")
      if found then solutions = found end
    end
    if solutions then
      return "#quadratzahlen((" .. numbers(values) .. "), loesungen: (" .. numbers(solutions) .. "))"
    end
    return "#quadratzahlen((" .. numbers(values) .. "))"
  elseif name == "kreuz" then
    local columns = parts[1] or "3"
    local summe
    local cell_part
    for _, part in ipairs(parts) do
      local found = part:match("^summe%s*=%s*(.+)$")
      if found then
        summe = found
      elseif not part:match("^%d+$") then
        cell_part = part
      end
    end
    local prefix = summe and ("summe: [" .. summe .. "], ") or ""
    return "#kreuz(" .. columns .. ", " .. prefix .. cells(cell_part or "") .. ")"
  elseif name == "lizenz" then
    return "#lizenz()"
  elseif name == "sprungfelder" then
    return "#sprungfelder["
  end
  error("Zeichnung: Unbekannter Katalogaufruf " .. name .. ".")
end

return M
