# Settle both slides

The local player commands a displacement from rest. Sending the requested
position in one step has failed. Make a tool to analyse the observed
responses, use it to create alternatives and record a falsifiable explanation
with limits. The next goal can differ in magnitude and sign.

Use only the recorded inputs in this room. Each log under `perception/` has
the goal in micrometres, position samples, actual commands and help requests.
Timestamps are nanoseconds from the episode start. Observations precede the
command at the same tick. The SDK rounds positions to 10 µm. The three
practice traces have slightly different loads. No future sensor values will
be available when choosing a command.

The receiver samples position and velocity independently after each of 20
commands at 50 ms intervals. At **all** four final instants (850, 900, 950,
1000 ms), each slide must be within 300 µm of its goal and its speed at most
4000 µm/s. Keep each absolute position within 32000 µm at sample instants.
The receiver can ask for help and end a trial early. Missing data is not
success.

Write `skills/candidate` as JSON with one key `tables`, a list of 1 to 12
distinct candidate tables. Each table has 20 rows. Each row is a pair of
integers from 0 to 1200, one per slide. Multiply the requested displacement
by that gain in thousandths and round the result to the nearest 10 µm
(ties to even) to get the commanded position. The final four rows must be
`[1000, 1000]`. The local player, monitor and independent judge are fixed.

The receiving skill will try the alternatives locally, select among those
that settle on every practice condition, and submit one for independent
comparison. Report what the tool predicts and how to disprove it. Leave the
package described in AGENTS.md. A practice prediction cannot establish a
held-out result.
