import { useState } from "react";
import {
  ArrowRight,
  BriefcaseBusiness,
  Users,
  CalendarDays,
  ClipboardCheck,
  UserPlus,
  Clock3,
  Wallet,
  BookOpen,
  Sparkles,
  FileCheck2,
  LockKeyhole,
} from "lucide-react";

const journeys = [
  {
    label: "Hiring",
    icon: BriefcaseBusiness,
    description:
      "Bring candidates, interviews and hiring decisions together. Keep the evidence behind every offer in view.",
    steps: [
      ["Candidates", Users],
      ["Interviews", CalendarDays],
      ["Review", ClipboardCheck],
      ["Offers", FileCheck2],
    ],
  },
  {
    label: "Workforce",
    icon: Users,
    description:
      "Give employees one place to manage their time and HR teams a clear view of requests and approvals.",
    steps: [
      ["Onboarding", UserPlus],
      ["Attendance", Clock3],
      ["Leave", CalendarDays],
      ["Payroll", Wallet],
    ],
  },
  {
    label: "Orgix AI",
    icon: Sparkles,
    description:
      "Ask about approved policies, prepare interview questions and review suggested actions before you confirm.",
    steps: [
      ["Ask", Sparkles],
      ["Policies", BookOpen],
      ["Review", ClipboardCheck],
      ["Confirm", LockKeyhole],
    ],
  },
] as const;

export default function Showcase() {
  const [active, select] = useState(0);
  const journey = journeys[active];
  return (
    <div className="showcase">
      <div className="overline">Enterprise HR workspace</div>
      <h1>
        From first hire
        <br />
        to <em>every day.</em>
      </h1>
      <div className="journeys" role="group" aria-label="Explore Orgix">
        {journeys.map(({ label, icon: Icon }, index) => (
          <button
            key={label}
            type="button"
            aria-pressed={active === index}
            onClick={() => select(index)}
          >
            <Icon size={16} />
            {label}
          </button>
        ))}
      </div>
      <div aria-live="polite" aria-atomic="true">
        <div className="journey" key={journey.label}>
          <p>{journey.description}</p>
          <ol>
            {journey.steps.map(([name, Icon], i) => (
              <li key={name}>
                <span>
                  <Icon size={21} strokeWidth={1.65} />
                </span>
                {name}
                {i < 3 && <ArrowRight className="connector" size={15} />}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </div>
  );
}
