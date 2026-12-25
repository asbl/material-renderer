-- pdfTeX und LuaTeX können die SVG-Dateien aus Markdown nicht direkt einbinden.
local directory = os.getenv("MATERIAL_LATEX_ASSETS")
local converted = {}
local count = 0

function Image(image)
  local original = image.src
  local mime, content = pandoc.mediabag.lookup(original)
  local svg = original:lower():match("%.svg$") or mime == "image/svg+xml"
  if not svg and mime ~= "application/pdf" then
    return nil
  end
  if not converted[original] then
    count = count + 1
    pandoc.system.make_directory(directory, true)
    local filename = "image-" .. count .. ".pdf"
    local output = pandoc.path.join({directory, filename})
    if not svg then
      local file = assert(io.open(output, "wb"))
      assert(file:write(content))
      assert(file:close())
    elseif content then
      pandoc.pipe("rsvg-convert", {"--format=pdf", "--output=" .. output}, content)
    else
      local path = original:gsub("%%(%x%x)", function(byte)
        return string.char(tonumber(byte, 16))
      end)
      pandoc.pipe("rsvg-convert", {"--format=pdf", "--output=" .. output, "--", path}, "")
    end
    converted[original] = pandoc.path.join({pandoc.path.filename(directory), filename})
  end
  image.src = converted[original]
  return image
end
