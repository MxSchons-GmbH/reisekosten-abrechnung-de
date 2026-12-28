# The rules behind the numbers

Sources: § 9 Abs. 4a EStG and the yearly BMF letter on travel abroad. The tables in `rates/` come from the letters of 2023-11-21 (for 2024), 2024-12-02 (for 2025) and 2025-12-05 (for 2026). This is a calculation aid, not tax advice.

## Which allowance

| Day | Allowance |
|---|---|
| 24 hours away | full rate |
| First and last day of a trip with a night away | partial rate, no minimum hours |
| Day trip over 8 hours | partial rate |
| Day trip up to 8 hours | none |

Germany: 28 EUR full, 14 EUR partial.

Out past midnight without sleeping away (`overnight: false`): the hours of both dates add up to one day trip, claimed on the longer day.

An end at 00:00 counts as the end of the day before. That is the cautious reading, and `check` points it out.

## Which country

- First day and days in between: the place reached before midnight, local time.
- Last day and day trips: the last place of work, not the place of arrival. After work abroad and in Germany on that same day, the last place abroad decides.
- A day in the middle of a trip that moves from abroad to Germany uses the German rate. The law may allow the foreign one, so `check` points it out.
- Some cities have their own rate. Otherwise the country's general rate ("im Übrigen") applies.
- Overseas territories missing from the table use the rate of the mother country.
- Other countries missing from the table get the Luxembourg rate (`unlisted: true`). The letter names a few exceptions, which the script knows: Micronesia uses the Philippines, and Guyana, Suriname and several Caribbean states use Trinidad and Tobago.
- Each day uses the table of its own year.

## Provided meals

If the company, or someone on its behalf, provides a meal, the day's allowance is cut: breakfast 20 %, lunch 40 %, dinner 40 % of the **full** rate, even on a partial day. The cut never exceeds the day's allowance. A hotel breakfast paid by the company counts. A meal the traveller pays does not.

Free meals on a flight, train or ship count too when the ticket is invoiced to the company and paid by it. The exception is a fare that clearly includes no meals (BMF letter of 2020-11-25, Rz. 65).

The allowance replaces the traveller's own food costs. Restaurant bills are never claimed on top.

## Limits

- After three months at the same place of work the allowance ends. Four weeks away restart the clock.
- One day earns one allowance. If two trips share a day, only the higher one counts: list the date under `skip_days` in the trip with the lower one, and enter that day's meals in the other.
- The place of work must not be the home or the regular place of work.

`reisekosten check` warns about all three. It never changes the numbers by itself.

## Not covered

Work these out by hand if they come up:

- Flights over more than two calendar days (R 9.6 Abs. 3 LStR: the days between take-off and landing use the Austrian rate).
- Flat rates for nights without a receipt. The `lodging` column has them for reference.
- Mileage for a private car.
- Meals the traveller partly pays for.
