# Equipment Manual — Walk-in Chiller #2 (and Display Chiller #1)

> SYNTHETIC DOCUMENT for the Shiftbook demo (ContextCon 2027). Fictional equipment; summary of a hypothetical manual, not a manufacturer manual.

## Walk-in chiller #2 — alarm codes

| Code / pattern | Meaning | First response |
|---|---|---|
| 1 beep | Door left open longer than 60 seconds | Close the door fully |
| 2 beeps | Door seal not flush | Check that nothing is trapped in the door gasket |
| 3 beeps (one cycle) | Temperature above 5 °C for 10 minutes | Check the seal and the temperature log |
| 3 cycles of beeps | Repeated alarm after the seal check | Call the manager (`chiller_alarm_cycles_to_call = 3`) |
| Continuous tone | Compressor fault | Stop opening the door; call the manager and the service line |

## Door seal check

1. Open the chiller and look at the rubber gasket all the way around the door.
2. Remove anything caught in the gasket (packaging, a bag clip, a baked tray).
3. Close the door firmly and check that the gasket is flush.
4. Look at the display: the alarm should clear within 30 seconds.

## Temperature log

- Target range: 0–4 °C for chiller #2, 2–6 °C for chiller #1.
- Log both readings at opening and at closing.
- If a reading is out of range: record the number, close the door, and re-check after 10 minutes.

## Known quirks

- The door seal on chiller #2 is worn at the bottom-left corner. A light push on that corner usually seats it.
- After a power cut the chiller beeps once when power returns — this is not a fault.

## Service contacts

- Internal: store manager (see opening/closing SOP).
- External service: written on the sticker inside the door; do not call the service line directly without the manager's approval.
