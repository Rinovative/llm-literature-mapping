# llm-literature-mapping

- Agent-operated literature mapping: the command `llm-literature-mapping` does the mechanical steps, an agent does the judgment work and files its findings through `store`, and one dataset per literature project renders to an HTML network, an xlsx inventory and a pptx overview. The agent's workflow is the skill `plugins/literature-mapping/skills/literature-mapping/SKILL.md`.
- Contracts: `plugins/literature-mapping/skills/literature-mapping/REFERENCE.md` (project folders, commands, data model, quote verification, outputs); checkout, releases and the map layout in `docs/development.md`; on the OST ICE cluster also `ice/AGENTS.md`.
- Literature projects are folders outside the checkout, and every command except `recover-texts` (which takes a cache and PDFs) takes its project folder as an explicit argument.
- Change records only through the commands: never edit, add or delete files of a project's `records/works/`, `records/resources/`, `records/candidates/`, `pdfs/`, `records/reports/` or `outputs/` by hand. The frame (`records/project.yaml`, `records/taxonomy/`, the optional architecture extension) is filled by the agent with the user.
- The agent never sets a check status: the code verifies each quote against the PDF text, and what it cannot confirm stays marked `unverified` (`missing` where there is no quote) in the views that show evidence (page, workbook, deck; the `.bib` carries no marks).
- `build` never replaces an output file, and a key or PDF name never changes once assigned.
- PDFs, API keys and built outputs never enter Git, and nothing logs in at a publisher.
- The working tree may hold uncommitted changes of its owner: review or change only the paths and question you are given.
