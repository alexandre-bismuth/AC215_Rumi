// The weekly email's days and times, as the API stores them ("monday", "08:30") and as people
// read them ("Monday", "8:30 AM"). Used by the account page and the email preview.

export const DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"];

export const dayLabel = (day) => day[0].toUpperCase() + day.slice(1);

// "08:30" → "8:30 AM"
export function timeLabel(value) {
  const [hour, minute] = value.split(":").map(Number);
  return `${hour % 12 || 12}:${String(minute).padStart(2, "0")} ${hour < 12 ? "AM" : "PM"}`;
}

// Every half hour, as the API accepts: "00:00" to "23:30".
export const TIMES = Array.from({ length: 48 }, (_, i) => `${String(Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"}`);
