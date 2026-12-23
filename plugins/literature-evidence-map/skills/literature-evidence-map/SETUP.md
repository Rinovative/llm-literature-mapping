# Setting up the workspace with the user

Once per workspace, before the first project, and again when the user asks. (A key a service refuses while you work on a project is no reason to stop: name it once, go on with what does not need it, and renew it by step 3 when the user is there.) Everything here is optional and free, and serves all projects.

**This is the place where you wait.** Explain, let the user choose, then set up one step after the other. Begin no project and no other work beside it until the setup is done or the user puts it off. (In the work on a project it is the other way round: there you never wait for a key or a PDF.)

**What was chosen** you keep as a comment line in `<workspace>/.secrets/api.env`, for example `# setup 2026-01-31: OpenAlex key, Zotero by itself`. `grep '^# setup' <file>` shows it without the keys. The commands need the file for `--env-file`, so make it even when nothing is set up (`mkdir -p -m 700 <workspace>/.secrets`, the file with mode 600). With such a line offer nothing again unless the user asks. What is set up already is not offered: `grep -c '^OPENALEX_API_KEY=.' <file>` (or `ZOTERO_API_KEY`) prints 1 for a key that is there, never its content.

## 1. Explain
Send the user this text in their language, complete, not shortened to keywords: who knows it skips over it. Leave out only what is set up already. Send it as a message of its own and end with: «Ask me whatever is unclear. Otherwise write "go on", then you can choose.» A dialog in the same message could cover the text.

> **What is this about?**
> The tool works without any setup. Two free additions make it find more: **OpenAlex** helps to find papers, **Zotero** helps to get their PDFs. You set each up once, for all your projects, and you can also do it later.
>
> **OpenAlex: finding papers**
> - **What it is:** a free public catalogue of scientific papers with titles, authors, abstracts and who cites whom. The papers themselves are not in it. The tool searches there.
> - **With a free key** the search reads the first 200 hits of every search phrase, or more when you want. **Without it** it reads only the first 100, and papers further down are missed.
> - **Who needs it:** everyone who wants the tool to search. When it only sorts papers you already have, you can do without.
> - **What you do:** create a free account, copy the key, paste it once.
> - **What OpenAlex sees:** the search phrases and the titles the tool looks up.
>
> **Zotero: getting PDFs that are not freely available**
> - **The problem:** to support a statement with a quote, the tool needs the paper's PDF. It downloads every freely available PDF by itself. Many papers are only at the publisher, behind a subscription, and those it cannot fetch.
> - **What Zotero is:** a free program for your computer that collects papers. It can look for the PDF of a paper by itself, in more places than the tool, and from your computer: inside your university's network or VPN some publishers let it through.
> - **How the two work together:** the tool puts the missing papers into a private group in Zotero. Zotero looks for their PDFs while it is open. The tool takes what was found, files it in your project and clears it out of the group. You do nothing for that.
> - **What is left:** some papers open only after a login in the browser. You get one list of them at the very end and decide whether you want to fetch them.
> - **What stays yours:** the tool works only in this one group. Your own Zotero library stays closed to it and is not uploaded for it. Zotero's free storage of 300 MB is enough, because the group is emptied again and again.
> - **What you do:** five steps, once: account and program, group, key, sync settings, a small plugin.
>
> **If you do not want that, there are three other ways for these PDFs:**
> - **Zotero with a list:** no account and no key. You open a list from me in Zotero, click «Find Full Text» and give me the export. You do this again for every round.
> - **By hand in the browser:** at the end you get a page with links, log in at the publisher and save each PDF yourself.
> - **Leave them out:** these papers are still in the map, sorted by their abstract, but without checked quotes.

## 2. Let them choose
On their word open a dialog (`AskUserQuestion`; without that tool, numbered options to answer with a number). Each question says in one sentence what it decides, each option what it brings and what they have to do, the recommended one first:
1. **OpenAlex key** (how far the search reads): set it up now · later · without.
2. **Missing PDFs** (how papers that are not freely available get their PDF): Zotero by itself · Zotero with a list · by hand at the end · leave them out. Recommend the first, for only a handful of papers by hand.
3. **How we go** (only when something is to be set up): step by step together · all steps at once, for those who know both services.

When they are unsure, ask what they have (a Zotero account? a university login? how many papers?) and recommend one way with a reason.

## 3. Set up
One step per message, with its number («step 2 of 5»): what it is for in a sentence, its link, exactly what to click, in the menu names of their language, and what they should see then. Say where a setting protects something of theirs. End your turn after each step and wait for their word; look at a picture they send, check yourself what you can, and answer a question before you go on. Give no step that is done already. With «all steps at once» send the whole list and check at the end.

**How a key gets to you.** Never through the chat, and you never print or read the key file. The command `literature-evidence-map store-key openalex --env-file <workspace>/.secrets/api.env` (or `zotero`) asks for it in a terminal without showing it, checks it with the service and keeps it only then. The user should only have to paste the key, so take the first way that works:
1. When you can open a terminal tab in their app, open one with this command; they paste the key and press Enter.
2. Otherwise prepare the file: make it when it is missing (folder mode 700, file mode 600), append the line `ZOTERO_API_KEY=` (or `OPENALEX_API_KEY=`) unless one is there, and open it in their editor when you can (`code <file>` in VS Code). They paste the key right behind the `=` and save. Then run the same `store-key` command yourself: without a terminal it asks nobody but checks the key that stands in the file.
3. As the last resort they open a terminal on this machine themselves and paste the finished command, which you give them with absolute paths.

### OpenAlex key
1. **Account and key:** <https://openalex.org/settings/api>, sign in or create a free account, copy the key.
2. **Paste it** as above.

Without a key set `pages_per_query` and `citation_pages_per_parent` to 1 in the `search` section of `records/project.yaml` right after every `init`, because OpenAlex then serves only the first page. Note this in the project's `records/discussion/start.md`; when a key comes later, take each of the two lines out again where that note stands and its value is still 1. A key OpenAlex refuses is wrong or expired: store a new one the same way, which replaces it and leaves the other key alone.

### Zotero by itself
1. **Account and program:** a free account (<https://www.zotero.org/user/register>) and the program on their own computer (<https://www.zotero.org/download/>). The program does the searching; the website cannot.
2. **Group,** the place where you and their Zotero exchange PDFs; one serves all projects. <https://www.zotero.org/groups/new>: name exactly `literature-evidence-map`, type "Private Membership", create. The settings page that follows is right as it stands (Private; reading, editing and files for any group member): "Save Settings".
3. **Key,** which lets you into the group and not into their own library. <https://www.zotero.org/settings/keys/new?name=literature-evidence-map&library_access=0&notes_access=0&write_access=0&all_groups=write>: nothing is ticked under Personal Library, Default Group Permissions stands on "Read/Write" (set it when it does not). The tool works only in this one group, but such a key would open every group they are in or join later. Say so; when they have others or want it strict, "Default Group Permissions" is "None", and under "Per Group Permissions" only `literature-evidence-map` gets "Read/Write". "Save Key", copy it, paste it as above. The answer names the group the key opens.
4. **Sync settings,** so that the program sees the group and brings the PDFs back. In the program Edit → Settings → Sync, on a Mac Zotero → Settings → Sync. Log in when it asks. Then in this order, so that their own library is not uploaded:
   - "Choose Libraries...": take the tick from My Library, leave it at `literature-evidence-map`. Somebody who synchronises their own library anyway leaves it as it is.
   - "Sync attachment files in My Library": no tick. "Sync attachment files in group libraries": tick.
   - "Sync automatically": tick, last.
   - Close the settings and click the round arrow at the top right once; the group appears at the bottom left.
5. **Plugin,** which starts the search, so that nobody has to click. Download <https://rinovative.github.io/literature-evidence-map/zotero/literature-evidence-map.xpi> (in Firefox right click → Save Link As), in Zotero Tools → Plugins, the gear at the top right, "Install Plugin From File...", choose the file. Without the plugin the user starts each search: in the group's collection one entry, Ctrl+A, right click → "Find Full Text".

Whether it all works shows in the first round of a project: after `zotero-find` entries stand in the group, and over the next minutes to hours they get their PDF or the tag `no-pdf-found`. Do not wait for that; tell the user what they will see, that Zotero has to be open for it, best in the network or VPN of their university, and look at the numbers of the next round. The browser button for the last PDFs by hand (Zotero Connector, <https://www.zotero.org/download/connectors>) can wait until somebody wants to do that.

### Zotero with a list
For a single round, without account and key: `missing --project P` writes `P/outputs/<name>-without-pdf.bib`. The user imports it into Zotero as a new collection, marks all entries, right click → "Find Full Text", then right click on the collection → Export Collection, format **BibTeX** with "Export Files", and puts the folder into `P/inbox/`; you run `collect --project P --cache C P/inbox/<folder>` and the commands it prints. An attachment without an entry needs "Create Parent Item" first.

### Publishers directly
There is no key for them. Elsevier and IEEE have interfaces of their own, but they hand out licensed full texts only under an agreement with the user's institution, which its library has to ask for (IEEE's terms for its interface also forbid collecting its content for use in an AI system), and the tool does not use them. Such papers come through Zotero or by hand.

## 4. Close
Say in a few sentences what is set up, what now runs by itself, what is left to them, and that they can change it at any time by asking. Write the comment line, then go on with `START.md`.
