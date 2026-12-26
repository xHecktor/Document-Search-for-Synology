# Searching

[Deutsch](../handbuch/suchen.md)

Enter a search term and select **Search** (or press Enter or F5). The results are
grouped by source: **Your files** (Universal Search), **Shared with me** (Synology
Drive), and **Recycle bin** when enabled.

The result list is headed **Search results**.

Under **Search → Search in**, choose **Name or content**, **name only**, or
**content only**. The line below the search box describes the current search.

To cancel a running search, use the same button or press Escape.

When you select **Search** or press F5, spelling checks started while typing get
up to 400 ms to finish. Enter completes the input and also waits up to 400 ms.
The app can apply unambiguous corrections before starting the search. Later
suggestions appear in the word's menu.

If you keep typing during the wait, the app searches for the current text once
the wait ends. Press Escape to cancel the pending search.

## Query syntax

| Input | Meaning |
|---|---|
| `invoice electricity` | Both words |
| `OR(invoice; receipt)` | Either word (also `invoice OR receipt`, `\|\|`) |
| `NOT(draft)` | Exclude this word (also `NOT draft`, `!draft`, `-draft`) |
| `holiday OR(march; may)` | Group terms |
| `"lease contract"` | Match this exact phrase |
| `invoic*` | Match the beginning of a word |
| `ma?` | Match any single character at the end |

Put the opening parenthesis directly after the function name and separate arguments
with `;`. The names of both languages always work: `OR`, `AND`, `NOT` and `ODER`,
`UND`, `NICHT`. Your search text stays as you type it; the **Searching for:** line
shows the names in the interface language.

Leading wildcards (`?nvoice`) and fuzzy searches (`invoice~`) are very slow on the
NAS and usually return no results. The app warns about them. Press F1 to open
**Search help**, which includes all examples, including date searches. **+** puts an
example into the search box.

![Search help below the search box with examples and explanations](../images/en/search-help.png)

## Related terms

**Related terms** expands your search with word forms such as “invoices” and,
optionally, terms from a dictionary. Each term shows its result count and can be
toggled separately. Manage your own terms and exclusions under
**Tools → Manage related terms …**.

![Menu of a search word with related terms](../images/en/related-terms.png)

Click a word in the **Searching for:** line to open its menu. Tick the terms to include; Enter applies them.

## Search filters

**+ Search filter** narrows the query sent to the NAS. The list is divided into
General, Document, Photo and further groups; the field at the top searches it.

![List of search filters, opened with "+ Search filter"](../images/en/search-filter-add.png)

Each search filter then appears as a chip below the search box. The pencil changes it,
✕ removes it. The **Searching for:** line sums up the search text and the filters.
Search filters take effect the next time you select **Search**.

![Three search filters as chips: extension, modification date and author](../images/en/search-filter-chips.png)

**Edit all …** shows all conditions in one window. Results have to meet all of them;
with **+ OR group**, one condition of the group is enough. The complete condition is
written as a sentence at the bottom.

![Window with all conditions of the search](../images/en/search-filter-editor.png)

Ctrl+click selects search filters for an OR group. If you have selected fewer
than two or more than eight eligible conditions, the bar next to
**Join as OR group** explains why the action is unavailable.

[Result filters](result-filters.md) narrow down the results already loaded.
Search filters apply to the next query sent to the NAS.

## My searches and history

!["My searches" menu with two saved searches](../images/en/saved-searches.png)

- **Ctrl+S** saves the current search and its filters under a name.
- Use **My searches** to load a saved search. Select **Search** to send it to the NAS.
- The down arrow in the search box (or F4) shows recent searches. Enter searches
  for the text you typed unless you select an entry with the arrow keys or
  mouse. The app loads filters only from an entry you explicitly select.
