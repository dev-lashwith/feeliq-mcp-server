"use client";

import React, { useEffect, useState } from "react";
import { getReportOptions, getScheduleReport, type ReportOptions, type ScheduleReport } from "./studioClient";

const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const reports = [
  ["free_faculty", "Free faculty"],
  ["free_rooms", "Free rooms"],
  ["workload", "Faculty workload"],
  ["clashes", "Schedule clashes"],
  ["master", "Master timetable"],
];

export function ReportsTab() {
  const [options, setOptions] = useState<ReportOptions | null>(null);
  const [report, setReport] = useState("free_faculty");
  const [day, setDay] = useState(days[(new Date().getDay() + 6) % 7]);
  const [semester, setSemester] = useState("");
  const [session, setSession] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [result, setResult] = useState<ScheduleReport | null>(null);
  const [query, setQuery] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const availability = report === "free_faculty" || report === "free_rooms";

  useEffect(() => {
    let active = true;
    getReportOptions().then(data => {
      if (!active) return;
      setOptions(data);
      if (data.sessions.length === 1) setSession(data.sessions[0]);
    }).catch(err => { if (active) setError(err.message || "Could not load report filters."); });
    return () => { active = false; };
  }, []);

  async function generate(event: React.FormEvent) {
    event.preventDefault();
    setError("");
    setResult(null);
    if (availability && ((!!start !== !!end) || (start && end <= start))) {
      setError("Enter both times with the end after the start, or leave both blank.");
      return;
    }
    const params = new URLSearchParams({ report, day, semester, session });
    if (availability && start && end) { params.set("start", start); params.set("end", end); }
    const nextQuery = params.toString();
    setLoading(true);
    try {
      const data = await getScheduleReport(nextQuery);
      setQuery(nextQuery);
      setResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not generate report.");
    } finally { setLoading(false); }
  }

  return (
    <section className="fq-reports">
      <header><h1>Schedule reports</h1>
        <p>Generate and download reports from your approved timetables.</p></header>
      {options && options.owned_timetables === 0 && <p role="status" className="fq-report-note">
        This account has no timetables. Upload and process a timetable using this account’s API key, then approve it to enable reports.
      </p>}
      {options && options.owned_timetables > 0 && options.approved_slots === 0 && <p role="status" className="fq-report-note">
        Your timetables have no approved schedule slots yet. Review and approve the extracted timetable to enable reports.
      </p>}
      <form className="fq-report-form" onSubmit={generate}>
        <label>Report type<select value={report} onChange={e => setReport(e.target.value)}>
          {reports.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select></label>
        <label>Day<select value={day} onChange={e => setDay(e.target.value)} disabled={report === "workload"}>
          {days.map(d => <option key={d}>{d}</option>)}
        </select></label>
        <label>Semester<select value={semester} onChange={e => setSemester(e.target.value)}>
          <option value="">All semesters</option>
          {options?.semesters.map(s => <option key={s}>{s}</option>)}
        </select></label>
        <label>Academic session<select value={session} onChange={e => setSession(e.target.value)}>
          <option value="">All sessions</option>
          {options?.sessions.map(s => <option key={s}>{s}</option>)}
        </select></label>
        {availability && <>
          <label>From time (optional)<input type="time" value={start} onChange={e => setStart(e.target.value)} /></label>
          <label>Until time (optional)<input type="time" value={end} onChange={e => setEnd(e.target.value)} /></label>
        </>}
        <button type="submit" disabled={loading}>{loading ? "Generating…" : "Generate report"}</button>
      </form>
      <p className="fq-report-note">Availability is calculated from scheduled classes. Without a time range, it uses the selected day’s first and last scheduled times.</p>
      {error && <p role="alert">{error}</p>}
      {result && <div className="fq-report-results">
        <div className="fq-report-heading"><h2>Report results <small>({result.count} rows)</small></h2>
          <a href={`/studio/api/reports?${query}&format=pdf`} download>Download PDF</a>
        </div>
        {result.count === 0 ? <p>No matching approved schedule data or results.</p> :
          <div className="fq-report-scroll"><table><thead><tr>
            {result.columns.map(c => <th key={c} scope="col">{c}</th>)}
          </tr></thead><tbody>{result.rows.map((row, i) => <tr key={i}>
            {row.map((cell, j) => <td key={j}>{cell}</td>)}
          </tr>)}</tbody></table></div>}
      </div>}
    </section>
  );
}
