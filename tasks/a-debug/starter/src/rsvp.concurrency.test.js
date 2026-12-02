import { describe, it, before } from "node:test";
import assert from "node:assert/strict";
import { rsvpToEvent } from "./rsvp.js";
import { getEvent, readAttendeeCount, _resetForTests } from "./store.js";

const EVENT_ID = "summer-demo-day";

// --- helpers ---------------------------------------------------------------

// Fire `count` RSVPs at the same moment and wait for all of them to finish.
function rsvpBurst(eventId, count) {
  return Promise.all(
      Array.from({ length: count }, (_, i) => rsvpToEvent(eventId, `user-${i}`))
  );
}

function withStatus(results, status) {
  return results.filter((r) => r.status === status);
}

// --- tests -----------------------------------------------------------------

describe("summer-demo-day: 6 people RSVP at the same moment", () => {
  // Setup, run once before the tests in this block (like a pytest fixture).
  // Six people RSVP simultaneously for a 3-seat event — a normal traffic
  // pattern right when an event announcement goes out.
  let event;
  let results;

  before(async () => {
    _resetForTests(EVENT_ID);
    event = getEvent(EVENT_ID);
    results = await rsvpBurst(EVENT_ID, 6);
  });

  it("confirms exactly as many people as there are seats", () => {
    const confirmed = withStatus(results, "confirmed").length;
    assert.equal(
        confirmed,
        event.capacity,
        `expected ${event.capacity} confirmed RSVPs, but got ${confirmed}`
    );
  });

  it("puts everyone else on the waitlist", () => {
    assert.equal(withStatus(results, "waitlisted").length, 6 - event.capacity);
  });

  it("gives waitlisted people unique positions in order", () => {
    const positions = withStatus(results, "waitlisted")
        .map((r) => r.position)
        .sort((a, b) => a - b);
    const expected = Array.from({ length: 6 - event.capacity }, (_, i) => i);
    assert.deepEqual(positions, expected);
  });

  it("stores the same number of attendees it confirmed", async () => {
    assert.equal(await readAttendeeCount(EVENT_ID), event.capacity);
  });
});

describe("summer-demo-day: a burst of 50 RSVPs", () => {
  let event;
  let results;

  before(async () => {
    _resetForTests(EVENT_ID);
    event = getEvent(EVENT_ID);
    results = await rsvpBurst(EVENT_ID, 50);
  });

  it("still confirms exactly as many people as there are seats", () => {
    assert.equal(withStatus(results, "confirmed").length, event.capacity);
  });

  it("stores the same number of attendees it confirmed", async () => {
    assert.equal(await readAttendeeCount(EVENT_ID), event.capacity);
  });
});

describe("unknown event", () => {
  it("returns not_found", async () => {
    assert.deepEqual(await rsvpToEvent("no-such-event", "user-1"), {
      status: "not_found",
    });
  });
});