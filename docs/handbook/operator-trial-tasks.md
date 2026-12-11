# Operator Trial Tasks (3–5 people, about 30 minutes each)

Version: 2026-11-08. Purpose: before real operators are available, ask classmates or teachers to try the platform from an operator's point of view, note where they get confused or stuck, and improve the interface accordingly. **Trials take place only in the offline rehearsal environment and never touch the production database.** Chinese original: [操作员试用任务.md](操作员试用任务.md).

## 1. Preparation

1. Double-click `启动Agent离线演练.cmd` ("start offline assistant rehearsal") in the project folder and wait until it opens in the browser (an address like `http://127.0.0.1:<port>/`). Keep the rehearsal window open.
2. Open another command line and run the following in the project folder to add a synthetic boiler to the rehearsal database (10 points, with synthetic faults and pre-placed alarms). `<preview folder>` is the newest folder under `tmp\agent-preview\`:
   `.venv\Scripts\python.exe -X utf8 scripts\seed_plant_fixture.py tmp\agent-preview\<preview folder>`
3. Change the browser address to `…/v2/#/overview`, sign in as `fixture-operator` (the password is shown in the rehearsal window) and choose "Synthetic boiler (10 points)" as the data source in the top bar. All of this is synthetic data.
4. The facilitator prepares a recording sheet (section 3), watches without giving hints, and the participant thinks aloud while working.

## 2. Six tasks

| # | Task (read out to the participant) | Done when |
| --- | --- | --- |
| 1 | Open the overview and tell me how many unacknowledged alarms there are and which component is marked red in the 3D view | Correct number and component |
| 2 | Open the highest-priority alarm, say which point it is and its value when triggered, then acknowledge it | The alarm state changes to "Acknowledged" |
| 3 | Choose another alarm whose cause you think is known, shelve it for 2 hours and give the reason | The list shows "Shelved" and the end time |
| 4 | In the alarm details, find "Possibly related components" and read out the first check suggestion | Read out correctly |
| 5 | Go to the "Optimization and control" page and look at a start/stop recommendation: adopt it, or reject it and choose a reason | The decision appears in the records table |
| 6 | At the top of the "Alarms and events" page, copy the draft shift hand-over summary and paste it into Notepad | The draft contains the number of alarms in this shift |

## 3. Recording sheet

| Participant | Task | Completed (yes / partly / no) | Time (s) | Where they got stuck, what they said |
| --- | --- | --- | --- | --- |
| A | 1 | | | |
| … | … | | | |

At the end, ask each participant to rate three statements from 1 to 5 (1 = strongly disagree, 5 = strongly agree):

1. I can quickly tell whether the boiler is currently running normally.
2. I know what to check next for an alarm.
3. I trust that the figures shown by the platform are well founded.

## 4. Afterwards

- Put the recording sheets and screenshots in `docs/research/<date>/operator-trial/` and rank what to change by the tasks where people got stuck most often.
- For tasks with a completion rate below 80% or an average score below 3, improve the interface or wording first, then retest with a new group.
- Classmates are not boiler house operators; real usability has to be tested by shift staff during shadow operation at the plant (see section 6 of the [Plant integration guide](plant-integration-guide.md)).
