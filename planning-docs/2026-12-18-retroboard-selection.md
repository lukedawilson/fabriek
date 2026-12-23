# Free Online Retroboard: Software Selection

Working document for selecting a free online retrospective board for team
retros of 6-10 people. Process: structured software selection (Phase 1
criteria, Phase 2 longlist, Phase 3 community verification, Phase 4
shortlist, Phase 5 optional test, Phase 6 recommendation). Every phase ends
in a user gate.

Canonical copy lives in this repo, under `planning-docs/`. The two prior
selections in this repo live under `spikes/`
(`spikes/persistent-memory-selection.md`,
`spikes/2026-12-03-ci-security-tool-selection.md`); this session writes only
under `planning-docs/`. No shared live mirror exists yet; a shareable copy
can be produced on request.

## Phase 1: Project Context and Criteria

### Inputs read

- User brief (2026-12-18):
  - "a free online retroboard"
  - "No free trials"
  - "Supports different board types (e.g. sailboat)"
  - "Basics - grouping, different retro phases"
- User constraint answers (2026-12-18):
  1. Team size: **6-10 people** per retro session.
  2. What "free" means: **a permanent free plan with limits is
     acceptable** ($0 forever, no credit card), as long as the caps do not
     bite at this scale: participants, boards, templates. A time-limited
     trial is not acceptable.
  3. Access: **link join, no accounts** for participants. The facilitator
     creates the board; participants open a link and enter a name, no
     signup.
  4. Retro phases: **guided phase flow**. The facilitator runs phases in
     order: brainstorm, group, vote, discuss, actions. Blind/private
     brainstorm is a plus.
  5. Board history: **one-off is fine**. The board only needs to work
     during the session; export is enough.
- Project context: the repo's requirements docs (`README.md`, `docs/`,
  `planning-docs/`, `aidlc-docs/`) contain no retroboard requirement; this
  is a standalone team-workflow tool selection, unrelated to fabriek's
  product surface. No project-specific technology, compliance, or
  integration constraint applies. House style follows the two prior
  selection documents under `spikes/`.

### What is being selected

A hosted online retrospective board for a team of 6-10 people. The
facilitator creates a board, picks a board type from a template set that
includes sailboat, and shares a link. Participants join without accounts
and contribute in a guided flow: brainstorm, group, vote, discuss, and
record actions. The whole thing must run on a permanent $0 plan that is
not a free trial.

### Hard constraints (disqualifying)

| # | Constraint | Source |
| --- | --- | --- |
| HC-1 | Free forever at this scale: a permanent $0 plan (no credit card, not a time-limited trial) that supports 6-10 participants per board and the required board types and phases. Free caps are acceptable when they limit things not needed here (long-term history, integrations, advanced branding). | User brief "No free trials", answer 2 |
| HC-2 | Participants join by link without creating an account. The facilitator creates the board; participants enter a display name and contribute. | User answer 3 |
| HC-3 | Multiple prebuilt board types, including sailboat, beyond a single fixed template. | User brief |
| HC-4 | Grouping/clustering of cards and a guided phase flow covering brainstorm, group, vote, discuss, actions. | User brief, answer 4 |
| HC-5 | Hosted online, browser-based, real-time collaborative; no install and no self-host required. | User brief "online retroboard" |

Usage assumption for scoring caps: a team of 6-10 runs regular retros (up
to roughly four boards a month). A cap on total or historical boards is
acceptable if boards can be deleted or a new board created when needed,
because long-term history is not required (answer 5). A participant cap
below 10, or a paid-only sale of sailboat or of the phase flow, fails
HC-1 or HC-3.

### Soft constraints (preferences)

- SC-1 Export: export a board or its results (CSV, PDF, Markdown, JSON, or
  image) so one-off boards can be archived (answer 5).
- SC-2 Anonymity: cards postable without attribution, or author names
  hidden during brainstorm, is a plus for candour (answer 3 did not
  require it).
- SC-3 Custom formats: custom columns/templates or phase editing beyond
  the prebuilt format set.
- SC-4 Facilitation extras: timers, blind/private brainstorming, dot-voting
  limits, action-item owners.
- SC-5 Low setup: board created and link shared in minutes with no
  workspace/org setup and no credit card.
- SC-6 Maintenance health: actively maintained product, recent updates,
  visible status/incident record, responsive support.
- SC-7 Privacy basics: published privacy policy, board deletion, no
  surprising reuse of retro content.

### Required feature/component inventory

Required (R) and optional (O):

1. **R1** Hosted web board, real-time collaboration; facilitator creates a
   board and shares a link.
2. **R2** Participants join via link without accounts; 6-10 concurrent
   participants; display name entry.
3. **R3** Board type templates: multiple prebuilt formats including
   sailboat; at least two other named retro formats (for example 4Ls,
   Start/Stop/Continue, Mad/Sad/Glad, Starfish).
4. **R4** Guided phase flow: brainstorm/collect, group, vote, discuss,
   actions, with the facilitator stepping the board through them.
5. **R5** Card creation and editing; grouping/clustering cards into
   groups/columns.
6. **R6** Voting: dot voting (per-participant budget preferred) with
   visible tallies.
7. **R7** Action items: capture actions in the discuss phase, ideally with
   an owner.
8. **R8** Facilitator controls: advance/control phases, timer, moderation.
9. **O1** Anonymous posting or hidden authors.
10. **O2** Export/archive of board contents.
11. **O3** Custom templates/columns/phase definitions.
12. **O4** Persistent board history and revisit (not required; free tier
    may omit).
13. **O5** Integrations (Slack, Jira, etc.) - not needed.

### Design deliverables

None. No wireframes, UI design, or design-tool handoff exist for this
selection; nothing here affects Figma integration.

### Template criteria explicitly N/A for this selection

SDK/library quality for a target stack, protocol/API compatibility,
token/session format, multitenancy/org support, scaling cost beyond the
free plan, admin UX, and design-tool integration: these assume a developer
platform or an org-scale SaaS. The target is a single team's 6-10 person
retro board on a free plan. Where privacy or compliance matters it collapses
into C14 (privacy and data handling).

### Weighted criteria (15)

Scoring: 1-5 per criterion. Weight 5 = critical: a score of 2 or less on
any weight-5 criterion disqualifies a candidate. Every criterion is
falsifiable from public sources (pricing page, plan comparison, help
center, templates gallery, feature docs, status page, review sites).

| ID | Criterion | Weight | Falsifiable from |
| --- | --- | --- | --- |
| C1 | Cost fit: permanent $0 plan, no card, not a trial; covers 6-10 participants, required templates, phases; caps do not bite at this scale | 5 | Pricing page and plan comparison; FAQ/checkout on card requirement |
| C2 | Board types: prebuilt template gallery includes sailboat plus at least two other named retro formats; templates usable on the free plan | 5 | Templates gallery; help/docs; plan feature list |
| C3 | Guided phase flow: built-in ordering brainstorm -> group -> vote -> discuss -> actions, facilitator advances phases | 5 | Product docs/help center; walkthrough video/demo |
| C4 | Grouping: cards can be grouped/clustered (drag into groups, group naming, group as unit); works 6-10 concurrent | 5 | Help docs; feature list; demo |
| C5 | Account-free participation: 6-10 participants join by link and display name, no signup, can add cards in real time | 5 | Help docs on joining; pricing plan comparison |
| C6 | Voting: dot voting with per-participant budget, visible tally, usable in the vote phase | 4 | Feature docs |
| C7 | Action items: capture and assign actions during discuss/actions phase | 4 | Feature docs |
| C8 | Facilitation controls: timers, blind/private brainstorm or hide-until-reveal, phase control | 4 | Feature docs |
| C9 | Setup and UX: board created and link shared in minutes, no workspace/org setup, clear interface for first-time participants | 4 | Quickstart docs; reviews |
| C10 | Maintenance health: updates within last 90 days, status/incident visibility, responsive support | 4 | Changelog/status page/GitHub (if OSS)/review recency |
| C11 | Anonymous posting: cards postable without attribution, or authors hidden | 3 | Feature docs |
| C12 | Export/archive: export board/results (CSV, PDF, Markdown, JSON, image) on the free plan | 3 | Feature docs; plan comparison |
| C13 | Custom formats: custom columns/templates or custom phase setup | 3 | Feature docs |
| C14 | Privacy and data handling: published privacy policy, GDPR posture, board deletion/retention controls | 3 | Privacy policy, DPA, help docs |
| C15 | Community and longevity: observable user base, reviews, length of operation, active community/support | 2 | Review sites; community forums; company about/changelog |

Weighted max score: weights sum to 59 (5x5 + 5x4 + 4x3 + 1x2 = 25 + 20 +
12 + 2) and every criterion is scored out of 5, so the maximum is 295.
Scores are reported as weighted totals and as a percentage of 295.

### Status quo candidate note

No incumbent tool was named. Baseline today would be an ad-hoc shared doc or
screen-share, which has no prebuilt board types, grouping, voting, or phase
flow, and cannot satisfy HC-2/HC-3/HC-4 as a product. It is not scored as a
candidate; the longlist is the option space.

## Phase 1 gate status

Approved 2026-12-18.

## Phase 2: Longlist

### Research method and working document

All facts below were read from live sources on 2026-12-18: pricing pages,
plan comparison tables, help and how-to docs, template galleries, privacy
pages, and changelogs. Training-data claims were not used. Where a claim
comes only from a secondary source (review aggregator or comparison page),
it is labelled as such and used only as a lead, not as the basis for a
score. Each candidate score is backed by source URLs in the evidence
section.

Working document: this file is the canonical copy. No external shared
document was created. This session has no HackMD, Notion, or Google Docs
credentials, and publishing outside the repo is an outward-facing action
that needs an explicit instruction. A shareable mirror can be produced on
request.

Scores for C15 (community and longevity) are provisional from observable
public presence (site age, changelog or blog activity, review mentions) and
are the main input for Phase 3 community verification. C10 (maintenance
health) was scored from visible update activity; absence of a changelog or
status page caps the score even when the product works.

### Candidate set

Fifteen candidates scored. Tools that clearly failed a hard constraint on
primary evidence were screened out before scoring and are listed after the
scored candidates.

| # | Candidate | Shape |
| --- | --- | --- |
| 1 | RetroRail | Hosted retro board with guest-hosted rooms, small team project |
| 2 | RetroPop | Hosted retro platform with guided stages and formats |
| 3 | Retromik | Free hosted retro and planning poker suite |
| 4 | Parabol | Meeting platform with retros, open-source core (BSL 1.1) |
| 5 | Neatro | Hosted agile retrospective tool with radars |
| 6 | Kollabe | Hosted retro, standup, and planning poker suite |
| 7 | RetroEP | No-account hosted retro board with anonymity modes |
| 8 | Retree | No-account free retro board |
| 9 | ProstoRetro | Free hosted retro tool with phase switching |
| 10 | FocusRetro | Hosted retro tool with phase timers |
| 11 | onretro | Anonymous temporary retro rooms |
| 12 | StickyRetro | Hosted retro board with AI grouping |
| 13 | EasyRetro | Hosted retro board platform |
| 14 | Happy Backlog | Free retrospective tool from a backlog service |
| 15 | ScrumPoi | Agile suite with planning poker and retros |

Screened out before scoring (primary source or clearly stated hard
constraint failure):

| Tool | Reason screened out |
| --- | --- |
| TeamRetro | No permanent free plan; 30-day free trial only (fails HC-1) |
| Retrium | No permanent free plan; 30-day free trial only (fails HC-1) |
| Spreo | Free Lite limited to one board and two other people (3 total), stored in browser cache (fails HC-1/C5) |
| RetroTool | Free plan has no Sailboat template, no grouping, no guided phase flow (fails HC-3/HC-4) |
| RetroAgent | Built-in phases are Lobby, Icebreaker, Brainstorm, Action points, Summary; no Group or Vote phase (fails HC-4) |
| Retroboard.site | No grouping and no guided phase flow (fails HC-4) |
| Estimioo | AI grouping and summaries replace manual grouping and dot voting (fails HC-4) |
| IdeaBoardz | No Sailboat template, no phases, no grouping; secondary source reports no active development since 2020 (fails HC-3/HC-4) |
| Retrospected | Pricing page 404; hosted free tier unverified; self-hosting option only confirmed |
| GoRetro | 30-day trial per comparison sources (fails HC-1) |
| ScrumJam | 10 free team sessions then paid per comparison sources, not a permanent free plan at this scale (fails HC-1) |
| Sailboat.live | Single-format sailboat board only (fails HC-3) |
| Miro, Mural, FigJam | General whiteboards without a guided retrospective phase flow; Miro free tier lacks voting and timer on free boards and account-free join is paid only per comparison sources (fails HC-2/HC-4) |
| TeleRetro | 3 free retros only per comparison sources (fails HC-1) |
| QRetro, Reetro, NextRetro, Echometer, RetroFlow | Not primary-verified in this research window; omitted rather than scored on secondary claims |

### Longlist scores

Scores are weighted totals out of 295. A candidate scoring 2 or less on a
weight-5 criterion (C1, C2, C3, C4, or C5) is disqualified regardless of
total.

| Rank | Candidate | Weighted | % | Status |
| --- | --- | --- | --- | --- |
| 1 | RetroRail | 253 | 85.8 | Passing |
| 2 | RetroPop | 252 | 85.4 | Passing |
| 3 | Retromik | 249 | 84.4 | Passing |
| 4 | Parabol | 248 | 84.1 | Disqualified: C5 = 2 (accounts required) |
| 5 | Neatro | 244 | 82.7 | Passing |
| 6 | Kollabe | 239 | 81.0 | Passing |
| 6 | RetroEP | 239 | 81.0 | Passing |
| 8 | Retree | 228 | 77.3 | Passing |
| 9 | ProstoRetro | 226 | 76.6 | Passing |
| 10 | FocusRetro | 222 | 75.3 | Disqualified: C2 = 2 (Sailboat not prebuilt) |
| 11 | onretro | 217 | 73.6 | Disqualified: C4 = 2 (no grouping) |
| 12 | StickyRetro | 214 | 72.5 | Disqualified: C3 = 2 (no guided phases) |
| 13 | EasyRetro | 210 | 71.2 | Disqualified: C1 = 2, C3 = 2 |
| 14 | Happy Backlog | 203 | 68.8 | Disqualified: C4 = 2 (no grouping) |
| 15 | ScrumPoi | 175 | 59.3 | Disqualified: C4 = 2 (no grouping) |

### Score matrix

Criterion weights in parentheses after each ID.

| Candidate | C1 (5) | C2 (5) | C3 (5) | C4 (5) | C5 (5) | C6 (4) | C7 (4) | C8 (4) | C9 (4) | C10 (4) | C11 (3) | C12 (3) | C13 (3) | C14 (3) | C15 (2) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| RetroRail | 5 | 5 | 4 | 5 | 5 | 4 | 4 | 4 | 4 | 5 | 4 | 4 | 3 | 4 | 2 |
| RetroPop | 4 | 5 | 5 | 5 | 5 | 5 | 5 | 5 | 4 | 4 | 5 | 1 | 2 | 4 | 2 |
| Retromik | 5 | 5 | 4 | 5 | 5 | 4 | 5 | 4 | 4 | 3 | 5 | 3 | 4 | 3 | 2 |
| Parabol | 4 | 5 | 5 | 5 | 2 | 5 | 5 | 5 | 2 | 5 | 4 | 3 | 4 | 4 | 5 |
| Neatro | 4 | 5 | 5 | 5 | 5 | 4 | 4 | 4 | 4 | 4 | 4 | 1 | 4 | 3 | 4 |
| Kollabe | 5 | 5 | 4 | 4 | 5 | 4 | 4 | 4 | 4 | 4 | 4 | 1 | 4 | 3 | 4 |
| RetroEP | 5 | 5 | 3 | 4 | 5 | 5 | 4 | 4 | 4 | 3 | 5 | 5 | 2 | 3 | 2 |
| Retree | 5 | 5 | 5 | 5 | 5 | 4 | 4 | 4 | 4 | 2 | 2 | 1 | 2 | 4 | 2 |
| ProstoRetro | 4 | 5 | 5 | 4 | 5 | 4 | 3 | 4 | 4 | 2 | 5 | 1 | 4 | 3 | 2 |
| FocusRetro | 3 | 2 | 4 | 5 | 5 | 4 | 5 | 5 | 4 | 3 | 5 | 1 | 4 | 3 | 2 |
| onretro | 5 | 5 | 3 | 2 | 5 | 3 | 4 | 3 | 4 | 3 | 5 | 4 | 2 | 4 | 2 |
| StickyRetro | 5 | 5 | 2 | 4 | 5 | 3 | 3 | 2 | 4 | 3 | 4 | 4 | 4 | 3 | 2 |
| EasyRetro | 2 | 5 | 2 | 4 | 4 | 4 | 4 | 3 | 4 | 4 | 2 | 4 | 4 | 3 | 5 |
| Happy Backlog | 4 | 5 | 3 | 2 | 5 | 4 | 4 | 3 | 4 | 2 | 5 | 4 | 1 | 2 | 2 |
| ScrumPoi | 3 | 5 | 3 | 2 | 5 | 2 | 3 | 3 | 4 | 3 | 2 | 1 | 2 | 2 | 2 |

### Evidence per candidate

**RetroRail** (https://retro-rail.com/, changelog
https://retro-rail.com/changelog).
- Free for every team, no plans, no trial, no seat limits, no ads.
  Guests join by link or join code with display name and no account; a
  guest can host a board (kept 7 days, stays theirs on signup). Signed-in
  users use Google, email, or magic link.
- Templates include Sailboat, Start/Stop/Continue, Mad/Sad/Glad, 4Ls, and
  a template gallery. Flow: private writing then reveal, group, vote,
  discuss, actions with owners; timer; Present mode; "You move the steps
  on and run the timer." Anonymous cards; hidden votes enforced by the
  database.
- Reports for every finished retro: print or download PDF, share a report
  link without sign-in, download action items CSV; Slack/Teams post and
  GitHub Issues. Finished sessions can be set to delete after 30, 90, or
  365 days. Changelog active through 2026-12-03 (reports and exports
  2026-11-12, early writing and regular retros 2026-11-16, API 2026-11-12).
- C13 is 3: template gallery confirmed, custom template or column editing
  not confirmed. C15 is 2: personal project funded by tips, limited
  observable community footprint. C3 is 4 because step control is
  confirmed but the full phase rule set is not detailed. C6 is 4 because
  hidden voting is confirmed but a numeric per-person budget is not
  stated.

**RetroPop** (https://retropop.app/pricing,
https://retropop.app/features, https://retropop.app/llms.txt).
- Free is EUR 0 forever: up to 3 boards per team, including archived
  boards; deleting a board frees a slot. Unlimited participants and
  guests. Pro is EUR 6 per team per month for unlimited boards.
- 25 formats including Sailboat, Start/Stop/Continue, 4Ls, Mad/Sad/Glad,
  Starfish. Guided stages with instructions; shared timers; facilitator
  controls move the team between stages, pause, and adjust timings.
  Teammates join the board with a link and name; only the facilitator
  needs a free account.
- Face-down cards; anonymous boards hide author, time, and order; hidden
  voting with a set number of votes per person and totals hidden until
  close. Card groups can be manual or suggested, and a group is voted and
  discussed as one. Focused discussion ordered by votes. Actions have
  owner, due date, expected result; recurring issue flags. EU hosting
  (Amsterdam), cookieless analytics.
- C1 is 4: the 3-board cap is acceptable because a board can be deleted
  and history is not required, though it is tighter than unlimited.
  C12 is 1: no export or download feature is documented on the pricing,
  features, or llms.txt pages. C13 is 2: 25 prebuilt formats are
  documented but custom columns or custom formats are not. C15 is 2: new
  product operated by Jack P Design (Denmark), limited observable
  community footprint. C6 is 5: per-person vote budget and hidden totals
  until close confirmed.

**Retromik** (https://retromik.com/,
https://retromik.com/how-to-run-a-retrospective,
https://retromik.com/faq).
- Completely free, no credit card, no session limits, unlimited
  retrospectives. Guests join by invite link without signing up; only the
  workspace creator needs an account. Cards and votes are anonymous
  server-side, not even the facilitator can see authors.
- Templates include Sailboat, Speed Car, Elephant in the Room, Weather
  Report, TV Drama, Achilles Heel, Basketball, Starfish, Match Day,
  Boxing Ring, Start Stop Continue, Mad Sad Glad, 4Ls, Plus/Delta, Kaizen,
  Lean Coffee, 5 Whys, and a custom format.
- Homepage phase tabs: WRITE, REVEAL, VOTE, GROUP, ACT. The how-to guide
  describes a six-phase flow built in: silent writing 5-10 minutes with
  cards concealed, voting with 3-5 tokens, discussion of top cards,
  reveal and group themes by dragging cards, action items with owner and
  due date, wrap-up with an exportable summary and pulse survey. The
  facilitator advances phases live.
- C3 is 4: all phases exist in the product, but the guide order
  (write, vote, discuss, group, actions) differs from the canonical
  brainstorm, group, vote, discuss, actions order. C12 is 3: an
  exportable summary is described, format not specified. C10 is 3: site
  active in 2026, no changelog or status page observed. C14 is 3: KVKK
  and privacy pages present; hosting region and retention controls are
  not detailed in the sources read. C15 is 2: small observable community.

**Parabol** (https://www.parabol.co/pricing/,
https://www.parabol.co/support/how-to-join-a-parabol-meeting,
https://www.parabol.co/templates/).
- Starter free: up to 2 teams per company, 10 meetings per month,
  unlimited users, 90+ meeting templates including Sailboat, 30-day
  meeting history, 2 custom templates, 7 integrations. Team is $8 per
  active user per month. Core is BSL 1.1.
- Guided phases: Icebreaker, Reflect, Group, Vote, Discuss, Summary;
  grouping, dot voting, actions, anonymity options, timers are strong.
- Fails C5 = 2 and HC-2: participants must sign in to an account and be
  team members. Invite links expire after 24 hours, email invites after 7
  days. Support docs confirm the join flow requires an account; several
  comparison sources (ProstoRetro Oct 2026, StickyRetro Nov 2026, others)
  say the same. The raw total of 248 would rank fourth; the
  disqualification is on account-free participation alone. C1 is 4: the
  10-meeting monthly cap exceeds the usage assumption and 2 teams covers
  one team. C12 is 3: export is not documented clearly in the pricing
  material read.

**Neatro** (https://neatro.io/pricing,
https://support.neatro.io/knowledge-base/how-to-run-a-retrospective).
- Free: up to 10 members, unlimited retrospectives and radars, 70+
  templates, basic facilitation tools, 30-day data history, no credit
  card, permanent. Premium adds unlimited members, unlimited custom
  templates, integrations, exports, advanced facilitation, and unlimited
  history.
- Guest mode lets participants join a retrospective without a Neatro
  account (guests cannot access reports). Guided steps confirmed in
  support docs: Comments -> Group -> Vote -> Action Plan -> Close report.
  Optional Icebreaker. In Group, participants can drag comments to group
  them and Neatro may suggest groups; all participants can group by
  default. In Vote, each participant has an equal number of votes to
  distribute, votes are hidden from other participants and from the
  facilitator, and the facilitator sees remaining counts. Action Plan has
  action items with owner. Timer adjustable at any step; facilitator
  clicks Confirm to move everyone to the next step. Sailboat is in the
  70+ template gallery.
- C1 is 4: the 10-member cap exactly equals the top of the team range.
  C12 is 1: exports are Premium-only. C13 is 4: free users can create
  custom templates per pricing FAQ. C14 is 3: privacy page present,
  hosting region not verified here. C15 is 4: established product,
  support docs and blog active in 2026.

**Kollabe** (https://kollabe.com/pricing,
https://kollabe.com/retrospectives).
- Free forever: retrospective meetings up to 4 per month, up to 10
  participants, 7-day history, 1 survey per board, basic planning poker,
  board templates, action items, comments, mobile support, no ads, no
  signup required for host or participants. Premium $29 per space per
  month adds unlimited meetings, unlimited participants, unlimited
  history, data export, permissions, AI features, and integrations.
- Full template library includes Sailboat and themed templates; product
  page says users can create custom formats or modify existing ones.
  Product and review pages describe drag-to-group, dot voting per board
  or column, anonymous mode, guided workflow with customizable steps and
  options to auto-advance, phase timer with audio.
- C12 is 1: Data Export is premium-only (free plan icon is a cross;
  confirmed in raw pricing HTML). C3 is 4 and C4 is 4: grouping, voting,
  and guided workflow are documented on product and review pages, but the
  free/premium boundary is not fully explicit: the pricing FAQ mentions
  "facilitation tools" under Premium ("if you want retrospectives, AI
  insights, or facilitation tools, Premium is the right choice") while
  the feature table lists Board Templates and Action Items on both plans.
  Verify grouping and guided workflow on the Free plan in Phase 3 or a
  live test. C1 is 5: 4 retros per month exactly meets the usage
  assumption. C14 is 3: privacy page exists, a secondary review reports
  US/Australia hosting. C15 is 4: product reports 87k retros.

**RetroEP** (https://retroep.com/, https://retroep.com/llms.txt,
https://retroep.com/guides/en/sailboat-retrospective/).
- Free; llms.txt states price free. No account and no install for anyone,
  including the facilitator. Up to 100 participants, optional room
  password. 50+ templates including Sailboat, Start/Stop/Continue, 4Ls,
  Mad/Sad/Glad, Starfish, Lean Coffee, DAKI, Pre-Mortem.
- One open board covers add cards, group, dot-vote, discuss, and capture
  action items. Five card author visibility/anonymity modes. Anonymous
  sprint survey included in export reports. Comments and emoji reactions.
  Live HH:MM:SS room countdown timer always visible. Host transfer and
  participant removal. CSV, Markdown, and PDF export. Password-protected
  archives kept 12 months. 12 languages, mobile responsive.
- C3 is 3: the phases exist in one flow with a visible timer and
  suggested silent writing, grouping, voting, discussion, but there is no
  explicit facilitator-locked phase progression documented. C4 is 4:
  grouping present, mechanics not detailed. C7 is 4: actions captured,
  owner assignment not explicitly documented. C13 is 2: custom templates
  not documented. C12 is 5: CSV, Markdown, and PDF export confirmed.
  C14 is 3: password archives and 12-month retention documented, privacy
  posture not detailed. C10 is 3 and C15 is 2: active in 2026, no
  changelog or established community footprint found.

**Retree** (https://retr.ee/).
- Free forever, no paid tier, no seat count. No accounts; participants
  enter a display name. 11 templates including Sailboat, Starfish, 4Ls,
  Mad/Sad/Glad, Start/Stop/Continue, DAKI, KALM, Rose Thorn Bud, Plus
  Delta, Went well/To improve/Ideas, Worked well/Kinda worked/Didn't.
- Built-in flow: Preparation (write privately, other cards blurred until
  grouping), Grouping (drag cards together), Voting (each person 3
  votes), Discussion (queue top item downward), actions with owner and
  status, host timer. Unlimited people. Retros do not expire yet and are
  deleted on request. Hosted in Nuremberg, Germany; cookieless analytics;
  funded by tips and sponsors.
- C12 is 1: no export feature found anywhere on the homepage. C11 is 2:
  no anonymous posting or hidden-author mode documented; cards carry the
  display name. C13 is 2: no custom templates or columns documented.
  C10 is 2: no changelog, status page, or update date observed. C7 is 4:
  owner and status confirmed, due date not mentioned. C6 is 4: fixed 3
  votes per person, visible tally not explicitly confirmed.

**ProstoRetro** (https://prostoretro.com/).
- Free ("It's free"; pricing page 404). 19 templates including Sailboat,
  Start/Stop/Continue, 4Ls, Mad/Sad/Glad, What Went Well, plus custom
  templates. No file export and no integrations or API (explicitly listed
  as gaps on its own comparison page; homepage confirms no export).
- Anonymous cards, fixed vote budget per person, anonymous voting, AI
  grouping and summaries, built-in timer. Phases switch on everyone's
  screen at once: warm-up, reflection, grouping, voting, discussion,
  action plan. Facilitator sees who is done. Action item review,
  reactions, mood surveys. Participants join by link without an account;
  only the facilitator needs an account (Google or email). Up to 100
  people per room; default room access is "Anyone".
- C4 is 4: a grouping phase and AI merging/summaries are documented;
  manual grouping is not clearly distinguished. C7 is 3: action items
  exist, owner assignment not documented. C10 is 2: last blog articles
  December 2024, footer 2026, a .ru mirror exists, no update log. C14 is
  3: terms and privacy pages present, details not reviewed. C15 is 2:
  small observable community.

**FocusRetro** (https://focusretro.com/pricing,
https://focusretro.com/templates,
https://focusretro.com/templates/sailboat).
- Free Starter forever: 3 personal boards per month, core retro
  templates, voting and reactions, phase timers, action items, private
  writing, anonymous cards, blind voting (totals revealed only after
  everyone votes), no card. Guests join by link without an account. Team
  is $12 per month billed annually for unlimited boards and workspace
  members, private boards, passwords.
- Homepage: stage timers, locked phases, topic grouping, moderation,
  cluster related cards, up to 20 people. But the templates page states:
  "The formats marked one-click are board templates in the create-board
  dialog; the rest run on a blank board with your own column names."
  Sailboat is listed among 26 formats but is NOT marked one-click, and
  its guide says to start a blank board and name columns Island, Wind,
  Anchors, Rocks. C2 = 2, disqualifying on HC-3 (Sailboat not prebuilt).
- C1 is 3: 3 boards per month versus usage assumption of up to about 4.
  C3 is 4: phase timers and locked phases confirmed, no named guided
  stage sequence. C4 is 5: topic grouping and clustering confirmed on
  homepage. C12 is 1: no export details found. C13 is 4: blank board
  allows custom columns. C10 is 3: site active 2026, no changelog or
  status observed.

**onretro** (https://onretro.io/).
- Free, no login for anyone including the room starter. Templates include
  Start/Stop/Continue, Mad/Sad/Glad, 4Ls, Sailboat, and more. Phases:
  Write, Reveal, Vote, Discuss, Act. Cards are anonymous in every
  template (author names never leave the server; reveal order shuffled).
  Up to 15 participants per room. Completed retro stays available 24 hours
  and is then auto-deleted. Action items with owners. Download full
  Markdown. Optional free account for history and Slack/Teams/Jira and
  other integrations.
- C4 = 2, disqualifying on HC-4: no grouping or clustering feature found
  anywhere on the site. C3 is 3: phases Include Write/Reveal/Vote/
  Discuss/Act but no Group phase. C6 is 3: Vote phase exists, per-person
  budget and visible tally not documented. C8 is 3: hide/reveal and
  phases, no timer documented. C12 is 4: Markdown download confirmed.
  C14 is 4: anonymous by design, 24-hour deletion, privacy page. C13 is
  2: custom formats not documented. C15 is 2: small observable community.

**StickyRetro** (https://www.stickyretro.com/pricing,
https://www.stickyretro.com/templates).
- Free forever: unlimited boards kept 90 days; guests join by link without
  an account (even the facilitator can create or join without signing up);
  real-time voting; anonymous cards; all 10 templates including Sailboat,
  Start/Stop/Continue, 4Ls, Mad/Sad/Glad, KPT, Lean Coffee, DAKI, 5 Whys,
  Classic, plus custom columns. Free boards are open to anyone with the
  link. Group similar cards into topics in one click: AI-assisted and
  manual grouping possible; card text is sent to an AI provider for
  suggestions unless manual or off, authors are never sent. PDF and Excel
  export. Action items on the homepage, but the Free plan feature list
  does not list them; Team adds carry-over action tracker, private
  boards, history, scheduled retros, summaries.
- C3 = 2, disqualifying on HC-4: no phase/timer/guided stage progression
  found on the site. C6 is 3: voting confirmed, per-person dot budget not
  documented. C8 is 2: no timer or phase control. C7 is 3: action items
  existence on free is unclear. C14 is 3: privacy page exists; AI provider
  receives card text during grouping unless disabled.

**EasyRetro** (https://easyretro.io/pricing.md,
https://easyretro.io/llms.txt,
changelog https://easyretro.io/changelog).
- Free $0: 1 public board per month, unlimited participants, 0 teams, 1
  survey per board; public boards are accessible to anyone with the link.
  Team is $21 per team per month billed annually. Paid monthly plans
  include a 7-day trial; the Free plan is permanent.
- 100+ templates including Sailboat, Start/Stop/Continue, Mad/Sad/Glad,
  4Ls. Drag-and-drop cards, merge and unmerge cards (manual grouping),
  AI grouping paid. Voting with a maximum votes per person per column,
  comments, timer, action items. Export PNG and CSV now free (changelog
  #47; PDF, Excel, DOCX still paid). Surveys.
- C1 = 2, disqualifying on HC-1: 1 public board per month versus usage up
  to about 4. C3 = 2: no built-in guided or locked phase flow; the blog
  describes a manual 5-step process. C5 is 4: participants do not need an
  account via the public link, but the free board is public to anyone
  with the link. C11 is 2: no anonymous posting option documented. C12
  is 4: PNG and CSV free. C13 is 4: customizable boards and columns.
  C15 is 5: established platform, G2 4.8, Capterra 4.6 per llms.txt.

**Happy Backlog** (https://happybacklog.com/tools/online-retrospective-tool).
- Free, no account for anyone, share link, live. Formats: Start Stop
  Continue, 4Ls, Sailboat, plus a 5-lens team health retrospective.
  Anonymous notes, configurable vote budget, action tracker with owner,
  PDF export. Phases: REFLECT -> VOTE -> IMPROVE, quiet writing, vote,
  discuss root causes, time-box each phase, review previous actions.
- C4 = 2, disqualifying on HC-4: no grouping or clustering mentioned on
  the page. C3 is 3: guided phases exist but no Group phase. C8 is 3:
  time-boxed phases, no live timer or moderation docs. C13 is 1: no
  custom formats. C14 is 2 and C15 is 2: no privacy details or community
  footprint found on the page.

**ScrumPoi** (https://scrumpoi.com/).
- Free plan covers planning poker and retrospectives for small teams,
  permanent team URLs; guests join by link without an account; an account
  is only needed for saved workspaces, history, and integrations.
  Templates include Start/Stop/Continue, Sailboat, 4Ls, Mad/Sad/Glad,
  KALM. Flow: blind write, reveal, vote agree/disagree/unsure, discuss,
  action items. Real-time sync; Jira read-only integration.
- C4 = 2, disqualifying on HC-4: no grouping or clustering feature
  mentioned. C6 is 2: voting is agree/disagree/unsure, not a dot budget.
  C1 is 3: "small teams" and pricing page 404 mean paid limits are not
  clearly published. C12 is 1: no export documented. C10 is 3, C15 is 2.

### What the longlist shows

Nine candidates pass all hard constraints. The passing field clusters
tightly at the top: RetroRail 253 (85.8 percent), RetroPop 252 (85.4),
Retromik 249 (84.4), then a gap to Neatro 244 (82.7), Kollabe and RetroEP
239 (81.0), Retree 228 (77.3), and ProstoRetro 226 (76.6). Parabol has
the fourth-highest raw total (248) but is disqualified because
participants must create accounts and join as team members; it remains
the strongest feature-rich option if the account-free constraint were
removed.

The top three differ in ways the scores capture:
- RetroRail has the best export set (PDF report plus action item CSV) and
  the clearest active maintenance trail (changelog through 2026-12-03),
  but is a personal project with a small community footprint and
  unconfirmed custom formats.
- RetroPop has the richest product surface on paper (25 formats, guided
  stages, manual or suggested grouping, hidden voting, actions with owner
  and due date, EU hosting), but no export is documented, custom formats
  are not documented, and it is a new small vendor.
- Retromik has the strongest anonymity guarantee (server-enforced author
  hiding even from the facilitator), guest join, many templates, a
  built-in phase flow, token voting, and actions with owner and due date,
  but its documented phase order differs from the canonical order, its
  export format is unspecified, and its community is small.

The field exposes a gap around export and verified community evidence.
Of the top nine, only RetroRail and RetroEP score 4 or 5 on C12, and
RetroEP is weaker on guided phase control and custom formats. Several
otherwise strong tools (Kollabe, Neatro, ProstoRetro) paywall export or
omit it (RetroPop, Retree). This is acceptable under the criteria because
export is a soft constraint (SC-1) and board history is optional, but it
matters for the user's answer 5 (one-off is fine, export is enough).

C15 is the least evidenced criterion: scores are provisional until Phase
3 checks review sites, Reddit, Hacker News, GitHub, and forums for user
reports on reliability, billing, data loss, and longevity. Kollabe's free
plan boundary for grouping and guided workflow also needs Phase 3 or a
live test, because the pricing page implies some facilitation features
are Premium while product pages present them as general features.

## Phase 2 gate status

Awaiting user approval (presented 2026-12-18).
