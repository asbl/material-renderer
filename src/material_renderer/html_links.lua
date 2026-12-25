local base = os.getenv("MATERIAL_HTML_LINK_BASE")

function Link(link)
  local target = link.target
  if target ~= "" and not target:match("^[/#?]") and not target:match("^%a[%w+.-]*:") then
    link.target = base .. "/" .. target
    return link
  end
end
