# PDF audit and OCR

[Deutsch](../handbuch/pdf-pruefung.md)

Scanned PDFs often contain no text for Universal Search to find. Open
**Tools → PDF audit and OCR …** (Ctrl+Shift+O) to find these PDFs and make them
searchable.

![PDF audit](../images/pdf-check.png)

## 1. Select and check PDF files

Add folders and select **Check PDFs**. The app checks locally available PDFs.
It needs your explicit permission to check network shares. Unchanged files use
the saved check results.

When the text looks suspicious, Tesseract compares a page with its image.
Open the menu next to **Check PDFs** and select **Check thoroughly (slower)** to
run this comparison on every PDF with text pages. The confirmation shows the
estimated extra time. You can keep using the list and cancel the check while it runs.

## 2. Select check results

**Text not readable** means the existing text layer contains mostly unusable
characters. **Text differs from the page image** means Tesseract found different
words in the image than in the text layer. **Partly searchable** and
**No extractable text** help you find image pages for OCR. **Pages for OCR** counts
the pages for the selected mode. On the right, the page list and
**Try OCR on this page** show which pages can be processed. Press Space to mark
the selected PDFs.

The **Hints** column flags features such as attachments, form values, large pages
or extra text in the page image. The tooltip, file information and CSV export
provide more detail. The **Hints** filter shows files with these features. Dynamic
XFA forms and PDF portfolios appear as separate results.

## 3. OCR

- **In this app** runs Tesseract (via OCRmyPDF) or PaddleOCR. Choose languages
  under **OCR languages**. If the app stops during a run, it offers to resume the
  queue when you next open the audit.
- **External program** sends files to an ABBYY FineReader Hot Folder. The app
  monitors files going out and coming back and shows the status of each file.
  It also shows whether ABBYY Hot Folder is running and warns if a PDF is not
  picked up for three minutes. ABBYY does not tell the app whether a task is
  started; check that in Hot Folder. **Cancel** in the row of a file deletes
  its copy in the handoff folder and forgets the order. The original stays
  unchanged.

When text is unreadable or differs from the page image, the app asks how to proceed.

- **Overlay a text layer** adds an invisible layer. The page image stays sharp and
  the PDF grows by the size of the new layer. Copying text or reading it aloud in
  another program can still use the original text.
- **Rebuild pages as images** removes the broken text layer and turns the processed
  pages into images. Text may look softer when zoomed in. Links and form fields on
  these pages are lost.

A single confirmation covers the permissions required for protected files, form
values, and replacing originals that contain attachments. An OCR copy can include
filled-in form values in the page text. The app checks the names and contents of
embedded attachments before saving.

**Output location.** You can replace the original (always with a backup), save
beside it with a suffix, save to a subfolder, or choose a separate folder. If OCR
recognizes too little text, the original stays as it is. The time budget per file
is 900 seconds plus 20 seconds for each affected page, capped at the configured
time limit.

**Processing capacity.** Under **Settings → Document processing**, **This PC**
shows the detected core count and memory. Select **Determine again** after a
hardware change. Set **Simultaneous pages** to **Automatic** or a fixed number.
Automatic uses one fewer than the number of cores and fits as many pages as
memory allows, up to eight. The memory requirement and estimated duration appear
below. The estimate improves with measurements from each run. The line under
the start button shows the estimated job duration. If little memory is free at
startup, the app processes fewer pages at once and shows a notice.

## OCR results

After the run, **OCR results** opens in the audit area. Select a row to view the
output file in text mode. The page list highlights processed pages.
**Show original** switches to the original or its backup. The **OCR result**
column on the **Check results** tab (which shows a count) contains saved results from
earlier runs.
Universal Search finds the added text after the next indexing pass.
