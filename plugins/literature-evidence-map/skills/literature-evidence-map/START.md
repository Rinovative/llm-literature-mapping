# Starting projects with the user

For every new project, one or many at once: ask how to start, look at what is there, name the settings, let the user say how to settle them, confirm once. Up to that confirmation you wait for the user; after it the work runs without waiting. Skip what the user has already said. Explain in full sentences and in their language; who knows it skips over it.

Choices go into a dialog (`AskUserQuestion`; without that tool, numbered options to answer with a number). A dialog can cover the text of the same message, so send a longer explanation as a message of its own first, and let each question and option stand on its own: what it means, what follows from it, the recommended one first.

## 1. How to start
Ask how they want to start; several ways can go together:

| Way | What happens then |
| --- | --- |
| **Order literature I have** | They name PDFs, reference lists or collections, for one project or many. You sort them into a map, and search further only when they want it. |
| **Discuss an idea or a question** | You talk the topic through in rounds, as in a chat, until the question is clear. Beside it you look up works on the web; as soon as the topic has a working title you settle the settings and create the project, so that `search` and `store` can file what you agree on. The title can change later. |
| **Go on from an earlier chat** | They give you the export or the log. You read it, say in a few lines where it stands, and go on from there. |
| **Continue a project that is here** | Only when the workspace holds some: list them with title, number of works and what is open (`status`). |

Somebody who does not know yet gets two or three questions from you (what is it for, what do you have, until when) and then your recommendation.

## 2. What is there
For literature they have, name the forms you can take, since many do not know that all of them work:
- folders with PDFs, also in sub-folders
- reference lists: `.bib` or `.ris`, for example from Citavi, EndNote or Mendeley
- a Zotero collection, best as an export with its files
- the bibliography of a paper or thesis, as PDF or text
- another project of this tool

Look into the folders yourself instead of asking for details, then show one numbered table: number, proposed title, source, how many works or PDFs. One source is one project unless they say otherwise; say so when two overlap much or one falls apart into two topics. Every project needs a title of its own: Zotero keeps their missing papers apart by it.

## 3. The settings of a project
Name them all once, briefly, with your recommendation for each project:

| Setting | What it decides | Choices | Recommend |
| --- | --- | --- | --- |
| **Title and language** | what the outputs show, and in which language | English or German | the language they write in, else English |
| **Search** | whether the map holds only their papers or grows | only order · search further | only order for finished work, search further for a running topic |
| **Sorting** (the frame in `SKILL.md`) | who decides on the guiding questions, topics and sub-topics, levels of importance, methods and filter menus | you propose, they confirm · you decide, they change it later | confirm for their main project, leave the others to you |
| **Reading** | which papers are read in full for statements with checked quotes; this uses most of their Claude plan | all · only the core papers, the others sorted by their abstract · none | all for the main project, the core papers for large collections they only want to order |
| **Missing PDFs** | what happens with papers that are not freely available | as set up for the workspace · leave them out | as set up |
| **Outputs** | what is built; a `.bib` always comes with it | knowledge graph · workbook · slides | all three |

## 4. How to settle them
Ask in a dialog, for one project without the second option:
- **All as recommended:** you begin with the table as it stands.
- **The same for all:** they choose each setting once, and it holds for every project.
- **Some differently:** they write it in their own words, for example «1 and 3 only order, 2 in German, the rest as recommended». What they do not name is as recommended.
- **Step by step:** every project and every setting on its own, one dialog each, with your recommendation first and a sentence why; later also each part of the sorting on its own instead of in one message.

They can change the way in the middle, for example after two projects say «the rest as recommended».

## 5. Confirm and begin
Show the table with what now holds for each project and their order, say once how much of their plan it will use, roughly, and that it can take several sessions, and let them confirm with one word. Then:
1. Create all projects with `init` and enter `literature`, `search_allowed` and `outputs` in each at once, so that a later session sees from the project folders what is still to do. What the project file has no field for (who confirms the sorting, which papers are read, what happens with missing PDFs) goes in a few lines into `records/discussion/start.md` of each project.
2. When they want to confirm the sorting of some projects, run `collect` for these first (where there is literature to collect) and propose all their sortings right away, so that the questions come while the user is there. Until the answer comes, work on the projects left to you.
3. From here the rules of `SKILL.md` hold: one project at a time to its finished outputs, no waiting, and the papers to fetch by hand once at the very end. What the user left to you or answered with «as recommended» you decide without asking again.
