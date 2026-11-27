function html.titles
    python -c '
import sys
from bs4 import BeautifulSoup

seen = set()
for element in BeautifulSoup(sys.stdin.read(), "html.parser").find_all(attrs={"title": True}):
    title = element["title"]
    if isinstance(title, list):
        title = " ".join(title)
    if title not in seen:
        print(title)
        seen.add(title)
'
end
