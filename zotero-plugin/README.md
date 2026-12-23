# Zotero plugin

literature-evidence-map puts papers without a PDF into your Zotero group `literature-evidence-map`. This small plugin lets Zotero look for their PDFs by itself, so you do not have to click «Find Full Text».

## What it does

- It starts after every sync, and once after Zotero starts.
- It looks at the group named `literature-evidence-map` and at no other library.
- It searches each entry that has no file, one after the other, with a pause of five seconds between two.
- A PDF that is found is attached to its entry. An entry without a result gets the tag `no-pdf-found` and is not searched again. Remove the tag to have it searched once more.
- Zotero's automatic sync sends the changes back. If you have turned it off, click the sync button when the search is done.

It opens no window: when a publisher asks for a captcha, the search goes on without that publisher. It has no settings. When nothing was found, it asks `doi.org` for a sign of life, so that a missing network does not count as «not found»; apart from that and Zotero's own search and sync, it sends nothing.

## Install

You need Zotero 7 to 11 on your computer, with your account set up for syncing.

1. Download [`literature-evidence-map.xpi`](https://rinovative.github.io/literature-evidence-map/zotero/literature-evidence-map.xpi). In Firefox, right-click the link and choose «Save Link As…», because Firefox tries to install the file itself.
2. In Zotero, open **Tools → Plugins**.
3. Click the gear and choose **Install Plugin From File…**, or drag the file into the window.

Zotero updates the plugin by itself.

## See that it runs

Leave Zotero open and sync. After a while, entries in the group have a PDF or the tag `no-pdf-found`. For details, turn on **Help → Debug Output Logging → Enable**, sync, and choose **View Output**: the plugin's lines start with `literature-evidence-map:`.

## Remove

Open **Tools → Plugins** and remove the plugin there. PDFs and tags stay in the group.
