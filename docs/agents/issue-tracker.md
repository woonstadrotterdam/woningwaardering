# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues. Use the `gh` CLI for all operations.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..."`. Use a heredoc for multi-line bodies.
- **Read an issue**: `gh issue view <number> --json number,title,body,labels,comments`.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Make an issue a sub-issue of a parent**: `gh issue create --parent <parent> ...`, or `gh issue edit <parent> --add-sub-issue <child>` afterwards (`gh` 2.94+). Older `gh`: `gh api --method POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>` (database id, as in **Blocking** below). Without sub-issues, put `Part of #<parent>` at the top of the child body.
- **Comment on an issue**: `gh issue comment <number> --body "..."`
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Close**: `gh issue close <number> --comment "..."`

Infer the repo from `git remote -v`; `gh` does this automatically when run inside a clone.

## Issue content

- Write titles and bodies in Dutch. This includes the headings of skill templates (e.g. the `/to-spec` spec).
- Prefix domain issues with the affected stelsel(s) and stelselgroep: `[ZEL] …`, `[ONZ] …` or `[ZEL/ONZ] Sanitair: …`.
- Give every domain issue that describes one change the sections of `.github/ISSUE_TEMPLATE/domeinlogica.md`: follow its comments, but leave them out of the body. This holds for a `/to-tickets` ticket too: its "What to build" goes under **Samenvatting**, its parent and blockers under **Relatie met andere issues**. A `/to-spec` spec and a `/wayfinder` ticket describe a plan or a question, not one change, and keep their own template.
- Link a rubric number to the name of its stelselgroep once, then use the name.
- For domain logic, add a **Bronnen** section that quotes the wettekst and/or the online beleidsboek verbatim, with article/paragraph number (see `docs/voor-ontwikkelaars/bronnen.md`). State explicitly what is a package assumption rather than a rule from the source, and where VERA data or the input model falls short.
- Let an acceptance criterion ask for a note in the implementatietoelichting only where `docs/implementatietoelichtingen/index.md` expects one, and name the deviation, choice or contradiction the note records.
- Write an acceptance criterion so that a reviewer can check it without reading the code: the output for a named input (punten, criterium, rapport, warning or error), or a text that a user reads, such as a note in the implementatietoelichting. Write "the rapport shows the zolder as overige ruimte", not "add a check to `classificeer_ruimte`". For a refactor, the criterion is that the output stays the same. Put a decision about where or how to build, for example from grilling, under **Aanpak**. A decision under **Aanpak** is binding: if the person who builds wants to do it differently, they ask the user. Do not repeat a rule of the repo in either section.
- The rules of the repo, such as `AGENTS.md`, `CODING_STANDARDS.md` and `docs/voor-ontwikkelaars/`, have priority over an acceptance criterion and over a decision under **Aanpak**. This does not apply to a criterion that changes a rule itself. Before you add `ready-for-agent` or `ready-for-human`, compare each criterion and each decision with these rules. If one conflicts with a rule, change it. If you find the conflict during the work, do not follow the criterion or the decision. Tell the user which one conflicts with which rule, and ask what to do.
- When an issue changes expected output (points, criterium-id's, rapport), say so, since that decides whether `task genereer-test-output` is in scope.
- Write every formula with brackets, for example `35% × (87 + 25)` instead of `35% van 87 + 25`.
- Mark the before-and-after numbers (see [`voor-en-na.md`](voor-en-na.md)) as an example, unless they come from the huurprijscheck. For each situation, name the input (a helper from `tests/input.py` or a huurprijscheck input) that produces the number. If nobody can name that input, the number is not a requirement.
- Add the label `impact eindgebruiker` when the issue will change, for users after upgrading: punten of huurprijs, criteriumnamen of criterium-id's, rapport, warnings of errors, or the publieke API of input (see `docs/voor-ontwikkelaars/releases.md`). On an issue it is an estimate; the PR confirms it. Reviewers use it to decide how intensively to review.

## Pull requests as a triage surface

**PRs as a request surface: no.** _(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

When set to `yes`, PRs run through the same labels and states as issues, using the `gh pr` equivalents:

- **Read a PR**: `gh pr view <number> --comments` and `gh pr diff <number>` for the diff.
- **List external PRs for triage**: `gh api --paginate 'repos/{owner}/{repo}/pulls?state=open' --jq '.[] | select(.author_association | IN("OWNER","MEMBER","COLLABORATOR") | not) | {number, title, author: .user.login, author_association, labels: [.labels[].name]}'`.
- **Comment / label / close**: `gh pr comment`, `gh pr edit --add-label`/`--remove-label`, `gh pr close`.

GitHub shares one number space across issues and PRs, so a bare `#42` may be either: resolve with `gh pr view 42` and fall back to `gh issue view 42`.

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Read it as in **Read an issue** above.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a single issue with **child** issues as tickets.

- **Map**: a single issue labelled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body. `gh issue create --label wayfinder:map`.
- **Child ticket**: an issue linked to the map as a GitHub sub-issue (see **Make an issue a sub-issue of a parent**). Where sub-issues aren't enabled, add the child to a task list in the map body and put `Part of #<map>` at the top of the child body. Labels: `wayfinder:<type>` (`research`/`prototype`/`grilling`/`task`). Once claimed, the ticket is assigned to the driving dev.
- **Blocking**: GitHub's **native issue dependencies**, the canonical, UI-visible representation. Add an edge with `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, where `<blocker-db-id>` is the blocker's numeric **database id** (`gh api repos/<owner>/<repo>/issues/<n> --jq .id`, _not_ the `#number` or `node_id`). GitHub reports `issue_dependencies_summary.blocked_by` (open blockers only, the live gate). Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body. A ticket is unblocked when every blocker is closed.
- **Frontier query**: list the map's open children (`gh issue list --state open`, scoped to the map's sub-issues / task list), drop any with an open blocker (`issue_dependencies_summary.blocked_by > 0`, or an open issue in the `Blocked by` line) or an assignee; first in map order wins.
- **Claim**: `gh issue edit <n> --add-assignee @me`, the session's first write.
- **Resolve**: `gh issue comment <n> --body "<answer>"`, then `gh issue close <n>`, then append a context pointer (gist + link) to the map's Decisions-so-far.
