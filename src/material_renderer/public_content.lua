-- Only public exports use this filter. Drop entire subtrees before other filters.
local function visible(element)
  for _, class in ipairs(element.classes) do
    if class == "notes" or class == "private" or class == "speaker-notes" then
      return {}
    end
  end
end

Div = visible
Span = visible
