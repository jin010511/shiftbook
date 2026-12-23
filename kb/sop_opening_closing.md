# Mirae Café — Opening & Closing SOP

> SYNTHETIC DOCUMENT for the Shiftbook demo (ContextCon 2027). Fictional store, no real brand or person.

## Opening (07:00–14:00)

1. Unlock the front door and disable the alarm. Do not leave the door propped while you are alone.
2. Switch on the POS and the card reader.
3. Check the temperatures of display chiller #1 and walk-in chiller #2 and **log both readings** on the daily sheet.
4. Start espresso grinder #1 and check the bean hopper.
5. Count the opening cash float: **KRW 100,000**. Record any difference above KRW 5,000 to the manager.
6. Check the delivery pick-up shelf and pick-up bags.

## Closing (14:00–22:00)

1. Clean the espresso machine and grinders.
2. Empty and wipe the display case.
3. Log leftover pastry waste.
4. Count the till. Whenever the till exceeds **KRW 100,000**, drop the excess cash to the safe in a sealed envelope and put it in the top drawer.
5. Mop the kitchen and turn off the hot water boiler.
6. Set the alarm and lock the back door.
7. Write the night shift note (handoff) before you leave.

## Cash handling

- Opening float: KRW 100,000.
- Cash drop threshold: **KRW 100,000** (see store rule `cash_drop_over_krw`). Drop to the safe, seal the envelope, top drawer.
- Do not keep more than one drop envelope in the register area.

## Escalation order (who to call)

1. Shift lead (the person on the next shift)
2. Store manager — Ji-woo Han

Call the manager immediately when:

- walk-in chiller #2 alarms for **3 cycles** after the door seal is pushed into place (`chiller_alarm_cycles_to_call`);
- a refund is over KRW 30,000, or involves opened food;
- anyone is injured;
- the safe or alarm cannot be locked.

## Age-restricted items

The store sells canned sparkling wine. Check ID for anyone who looks under 19; do not sell to a minor (`age_check_under`).

## End of shift

A shift is not finished until the handoff note is written. The next shift inherits whatever you write here.
