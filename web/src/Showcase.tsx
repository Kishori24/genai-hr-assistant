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
    label: "Talent",
    icon: BriefcaseBusiness,
    description:
      "From discovering exceptional talent to making confident hiring decisions.",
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
      "Connect your people, simplify operations and build better workplaces.",
    steps: [
      ["Onboarding", UserPlus],
      ["Attendance", Clock3],
      ["Leave", CalendarDays],
      ["Payroll", Wallet],
    ],
  },
  {
    label: "Veymant AI",
    icon: Sparkles,
    description:
      "Turn complex HR tasks into intelligent actions with your AI-powered workforce assistant.",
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
      <svg
        aria-hidden="true"
        className="constellation"
        viewBox="0 0 760 280"
        fill="none"
      >
        <g stroke="currentColor" strokeWidth="1.2">
          <path d="M0 222 Q133 41 300 167 T760 46" />
          <path d="M0 263 Q149 14 300 167 T760 110" />
          <path d="M0 176 Q130 95 300 167 T760 13" />
          <path d="M70 202 L190 120 300 167 456 213 614 159 693 109" />
        </g>
        {[
          [70, 202],
          [190, 120],
          [300, 167],
          [456, 213],
          [614, 159],
          [693, 109],
        ].map(([x, y], i) => (
          <circle
            key={x}
            cx={x}
            cy={y}
            r={i === 2 ? 7 : 4}
            fill={i === 2 ? "#e3bf80" : "currentColor"}
            style={{ animationDelay: i * 0.45 + "s" }}
          />
        ))}
      </svg>
      <div className="overline">The Intelligent HR Workspace</div>
      <h1>
        Beyond managing people.
        <br />
        <em>Empowering potential.</em>
      </h1>
      <p className="mission">
        One intelligent platform for people, decisions and everything in
        between.
      </p>
      <div className="journeys" role="group" aria-label="Explore Veymant">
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
