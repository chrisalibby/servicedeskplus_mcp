# Using ServiceDesk Plus through Claude

A practical guide to what you can ask Claude to do once the MCP server is connected — see
[SETUP.md](SETUP.md) if you haven't configured it yet.

## How it works

You talk to Claude in plain language — "close ticket 47201 with a note that I replaced the
cable" — and Claude translates that into one or more calls to the 162 tools this server
exposes (list/create/update/close, notes, tasks, worklogs, attachments, approvals, and more
across requests, problems, changes, releases, projects, assets, CMDB, the knowledge base,
contracts, and purchase orders). Every action runs under **your own SDP API key**, so it shows
up in ServiceDesk Plus's audit trail attributed to you, exactly as if you'd clicked the button
yourself.

## Example prompts by workflow

### Ticket triage

> "List my open tickets assigned to me."
> "Show me all requests in the 'User Administration' category that are still open."
> "Search request subjects for 'VPN'."
> "What tickets are assigned to Jane Smith right now?"

All `list_requests` filters combine, e.g. "my open tickets opened since October 1" is a single call.
It also accepts a saved list view (`view`, e.g. `Open_User`, `Overdue_User`, or a custom
view); `list_request_filters` lists them.

### Working a ticket

> "Add a note to ticket 47201 saying I've escalated this to the network team."
> "Edit that last note on 47201, I made a typo."
> "Add a task to ticket 47201: 'Confirm with vendor', due tomorrow."
> "Set the resolution on 47201 to: replaced the failing switch port."
> "Close ticket 47201."

Closure comments are capped at 250 characters on this instance — if you need to record more
detail than that, put the long version in a note first, then close with a short summary.

### Tasks

> "What tasks are assigned to me that are still open?"
> "Add a task to ticket 47201 for Jane, due Friday, estimated two hours, high priority."
> "Close task 13726 on ticket 47201."
> "Make task B on ticket 47201 wait until task A is done."

`list_tasks` searches every module at once. To act on a task that belongs to a request,
problem, change, project or release, the tools need the parent too (e.g. request 47201); the
task list shows each task's parent.

### Attachments

> "Pull the .eml attachment off ticket 47201 and save it to my Downloads folder."
> "List the attachments on ticket 47201."
> "Upload this screenshot as evidence on ticket 47201."

### Assignment

> "Assign ticket 47201 to Jane Smith."
> "Pick up ticket 47201 for myself."

Technicians can be specified by display name (e.g. "Jane Smith") or email — both resolve to the
right technician ID. Assignment fails if category/subcategory aren't set yet — set them in the
same request as the assignment if needed.

### Merging duplicates

> "Merge ticket 47205 into 47201, they're duplicates."

**This is irreversible.** The merged-away ticket becomes permanently unfetchable afterward —
there's no un-merge and no restore from trash. Double-check the ticket numbers before asking
for a merge.

### Associating with problems/changes

> "Associate ticket 47201 with problem 41 as the underlying cause."
> "Link ticket 47201 to change 89 as the change that initiated it."
> "Remove the problem association from ticket 47201."

### Request approvals

The approval workflow is multi-step and order-dependent:

> "Add an approval level to ticket 47201 with Chris Libby as the approver."
> "Send the approval notification for that approval."
> "Approve it."

Approving fails with "Recommendation mail is not yet sent" until the notification step has run
at least once — always send the notification before approving. Sending a notification emails
the approver for real, so only point this at people who should actually receive that email.

### Asset management

> "Create an asset for a new laptop, serial CNU1234ABC, product 'Dell Latitude 5540'."
> "Set the depreciation on that asset to straight-line over 36 months, salvage value $100."
> "Look up the asset with serial number CNU1234ABC."

> "Show me the history and installed software for asset 1001."
> "Add a $45 service cost to that laptop for the fan replacement."
> "Link asset 1001 to RE-50123."
> "Loan the loaner hotspot to jdoe@example.com until Friday." / "Mark it returned."
> "Mark the software 'Example Toolbar' as Prohibited."

Products and product types can be given by name — they're resolved against the live catalog
(with close-match suggestions if the name doesn't match anything). Asset deletion is
**permanent**, unlike request deletion (which only trashes).

Assigning an asset takes the user's email, name or ID; changing its state takes an optional
`state_comment` that lands in the asset history. To loan an asset it must be loanable and have
`retain_user_site` off (`update_asset(loanable=True, retain_user_site=False)`). Returning a loan
moves the asset back to In Store; SDP closes the loan once every asset on it is back. Loans
can't be deleted through the API.

### Contacts

> "Who is jdoe@example.com?"
> "List everyone in Accounting at the Main Office."
> "Who reports to Sam Boss (sboss@example.com)?"
> "Find the VIP users."
> "Add a contact for Jane Doe, jdoe@example.com, Teller in Lending, reporting to sboss@example.com."

Contacts are SDP's user directory (`/users`). Once a contact exists, SDP treats name, email,
phone, job title, department, manager, VIP and employee ID as directory fields and refuses to
change them through the API, and the API can't delete a contact; fix or remove one in the SDP
UI. Give a manager by email, not name: several accounts can share a display name.

### Purchase orders and contracts

> "List open purchase orders."
> "Create a purchase order for 10 laptops from CDW."
> "Show me contract details for the Spectrum internet contract."
> "Create a new contract for our backup vendor, expiring next year."

### Projects and releases

> "Create a project called 'Q3 network refresh'."
> "Add a milestone to that project for the switch replacement phase."
> "Add me as a member of the network refresh project."
> "Create a release for the firewall firmware update."
> "Add a task to that release." (releases require a `stage` on tasks — Claude will ask which
> stage, e.g. Planning, if you don't specify one; projects don't have this requirement)

### Knowledge base

> "Search the knowledge base for 'password reset'."
> "Create a solution article titled 'VPN setup for new hires' under the 'Onboarding' topic."

Creating a solution article requires a topic — if none fits, create one first ("create a
knowledge base topic called 'Onboarding'"). Deleting an article is two steps under the hood
(move to trash, then purge) but Claude handles both as one request.

> "Which approved articles mention 'certificate' in the body?"
> "Set a review date of June 1 on article 143 and make me the owner."
> "Which requests has article 143 been applied to?"
> "Comment on article 143 that the screenshots are out of date."

Likes/dislikes and linking related articles aren't available through the API here; related
articles can be read but not added.

### Preventive maintenance

> "What preventive maintenance schedules run this month?"
> "Which maintenance schedules are suspended?"
> "Create a maintenance schedule that raises 'Check firewall firmware' every first of the
> month at 8am, category Servers / File Shares, assigned to me."
> "Change the patch check to run every Tuesday until the end of next year."
> "Suspend the Christmas Clubs schedule."

Schedules raise a request each time they run. Monthly schedules use days of the month (the
API rejects "first Monday"-style rules). Changing part of a schedule keeps the rest. "Run it
now" creates a real request immediately.

## Quirks to know

- **Date filters don't combine.** `list_requests` with `opened_after`/`opened_before`/
  `due_before` can't also filter by status or technician in the same call — ask for these
  separately.
- **Urgency isn't settable.** This SDP instance rejects the urgency field entirely on requests
  — use priority instead (Low/Normal/Medium/High).
- **Request worklogs may not post.** Logging time directly on a *request* (not a problem or
  change) can fail with a 400 on some instances, including this one — the same worklog action
  works fine on problems and changes. If a request worklog add fails, mention it and Claude can
  suggest logging it as a note instead.
- **Changes rate-limit bursts of creates.** If you create several changes back-to-back, SDP may
  temporarily block further `POST /changes` calls ("maximum access limit exceeded") — wait a
  bit and retry.
- **Closing a change may require workflow progression.** Some changes can't jump straight to a
  closed state — they need to move through review/approval/in-progress stages first, matching
  how the SDP UI enforces change workflows.
- **CI relationships can't be added yet** — listing relationships on a configuration item works,
  but creating new ones is an unresolved gap in the current tool set.
- **No email replies/forwards.** There's no way to actually send an email reply or forward from
  a ticket through this integration — the underlying API can only save an unsent draft, so it
  isn't wired up as a tool. Add a note instead if you need to record what you'd have said.
- **No @mentions on notes** — SDP's note API has no field for notifying a specific person; if
  you need someone looped in, mention it in the note text and follow up separately.
