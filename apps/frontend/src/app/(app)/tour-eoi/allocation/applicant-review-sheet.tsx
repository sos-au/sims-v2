import {
  createContext,
  useCallback,
  useContext,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import Link from "next/link";
import Button from "@mui/material/Button";
import Drawer from "@mui/material/Drawer";
import IconButton from "@mui/material/IconButton";
import Typography from "@mui/material/Typography";
import { X } from "lucide-react";
import type { TourAllocationWorkspace } from "@/lib/api-types";
import { tourRoleLabel, type TourHost } from "@/lib/tour-allocation";
import { attendanceUnit } from "@/lib/tour-eoi";
import { formatDisplayDate } from "@/lib/utils";
import { allocationSubAreaName } from "./area-path";
import { rosterAvailabilityLabel } from "./roster-availability";
import { ApplicantAvatar } from "./applicant-avatar";
import styles from "./applicant-review-sheet.module.css";

type Applicant = TourAllocationWorkspace["candidates"][number];
type Review = {
  candidate: Applicant;
  centre: string;
  age: number | null;
  attendance: { days: number | null; label: string };
  current: string[];
  previous: string[];
  profileHref?: string;
  host: TourHost;
  placements: TourAllocationWorkspace["assignments"];
};

type OpenReview = (applicant: Review, trigger: HTMLButtonElement) => void;
const OpenReviewContext = createContext<OpenReview | null>(null);

/** A single drawer for the page, regardless of how many applicants are visible. */
export function ApplicantReviewProvider({ children }: { children: ReactNode }) {
  const [review, setReview] = useState<Review | null>(null);
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const titleId = useId();
  const descriptionId = useId();
  const showReview = useCallback<OpenReview>((applicant, trigger) => {
    triggerRef.current = trigger;
    setReview(applicant);
    setOpen(true);
  }, []);
  const close = () => setOpen(false);
  return (
    <OpenReviewContext.Provider value={showReview}>
      {children}
      <Drawer
        anchor="right"
        open={open}
        onClose={close}
        ModalProps={{ disableRestoreFocus: true }}
        slotProps={{
          paper: {
            role: "dialog",
            "aria-modal": true,
            "aria-labelledby": titleId,
            "aria-describedby": descriptionId,
            className: styles.sheet,
          },
          transition: {
            onEnter: () => titleRef.current?.focus({ preventScroll: true }),
            onExited: () => {
              setReview(null);
              const trigger = triggerRef.current;
              if (trigger?.isConnected) trigger.focus({ preventScroll: true });
              triggerRef.current = null;
            },
          },
        }}
      >
        {review && (
          <>
            <header className={styles.header}>
              <div className={styles.identity}>
                <ApplicantAvatar person={review.candidate} />
                <div>
                  <Typography
                    component="h2"
                    variant="h6"
                    ref={titleRef}
                    id={titleId}
                    tabIndex={-1}
                  >
                    {review.candidate.display_name}
                  </Typography>
                  <Typography
                    component="p"
                    variant="body2"
                    color="text.secondary"
                    id={descriptionId}
                  >
                    {review.centre} ·{" "}
                    {review.age === null
                      ? "Age unknown"
                      : `Age (approx.): ${review.age}`}
                  </Typography>
                </div>
              </div>
              <IconButton aria-label="Close" onClick={close} size="medium">
                <X size={20} />
              </IconButton>
            </header>
            <ReviewDetails review={review} />
          </>
        )}
      </Drawer>
    </OpenReviewContext.Provider>
  );
}

export function ApplicantReviewTrigger({ review }: { review: Review }) {
  const openReview = useContext(OpenReviewContext);
  return (
    <Button
      variant="text"
      size="small"
      className={styles.trigger}
      aria-haspopup="dialog"
      aria-label={`Review applicant: ${review.candidate.display_name}`}
      onClick={(event) => openReview?.(review, event.currentTarget)}
    >
      Review applicant
    </Button>
  );
}

const formatDates = (dates: string[]) =>
  dates.map((date) => formatDisplayDate(date) ?? date).join(", ");

function ReviewDetails({ review }: { review: Review }) {
  const {
    candidate: c,
    attendance,
    previous,
    current,
    host,
    placements,
    profileHref,
  } = review;
  return (
    <div className={styles.body}>
      <section>
        <h3>Availability</h3>
        <p>{rosterAvailabilityLabel(c.availability)}</p>
        {!!c.available_dates?.length && (
          <p>Available on: {formatDates(c.available_dates)}</p>
        )}
        {!!c.unavailable_dates?.length && (
          <p>Unavailable: {formatDates(c.unavailable_dates)}</p>
        )}
      </section>
      <section>
        <h3>Tour allocation</h3>
        {placements.length ? (
          <ul>
            {placements.map((p) => (
              <li key={p.id}>
                {allocationSubAreaName(p.target_label, p.sub_area_name)} ·{" "}
                {tourRoleLabel(host, p.role)}
              </li>
            ))}
          </ul>
        ) : (
          <p>Unassigned</p>
        )}
      </section>
      <section>
        <h3>{attendance.label}</h3>
        <p>
          {attendance.days === null
            ? "Unavailable"
            : `${attendance.days} ${attendanceUnit("all", attendance.days)}`}
        </p>
      </section>
      <section>
        <h3>Current seva</h3>
        <ul>
          {current.map((label) => (
            <li key={label}>{label}</li>
          ))}
        </ul>
      </section>
      <section>
        <h3>Last Tour Seva</h3>
        <ul>
          {previous.map((label) => (
            <li key={label}>{label}</li>
          ))}
        </ul>
      </section>
      {c.phone_number && (
        <section>
          <h3>Phone</h3>
          <p>{c.phone_number}</p>
        </section>
      )}
      {c.identity_mode === "guest" && (
        <section>
          <h3>Guest submission ID</h3>
          <code>{c.submission_id}</code>
          {!c.sevadar_id && (
            <p>No local SIMS match · attendance and seva history unavailable</p>
          )}
        </section>
      )}
      {profileHref && (
        <Button
          component={Link}
          variant="outlined"
          size="small"
          href={profileHref}
          prefetch={false}
        >
          Open SIMS profile
        </Button>
      )}
    </div>
  );
}
