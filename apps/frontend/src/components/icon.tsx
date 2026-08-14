"use client";

/**
 * Icon registry — maps the prototype's inline icon names to lucide-react
 * equivalents so the ported screens read the same as the design source.
 * Usage: <Icon name="rotation" className="size-4" />
 */
import {
  LayoutDashboard,
  Users,
  UserRound,
  ListChecks,
  ClipboardCheck,
  BarChart3,
  RotateCw,
  FileText,
  Settings,
  Search,
  ChevronDown,
  ChevronRight,
  ChevronLeft,
  Plus,
  Bell,
  Filter,
  Download,
  Upload,
  QrCode,
  Phone,
  Mail,
  MapPin,
  Calendar,
  Clock,
  Check,
  CheckCircle2,
  X,
  MoreHorizontal,
  Pencil,
  Star,
  IdCard,
  Globe,
  Flag,
  ArrowRight,
  TriangleAlert,
  Sparkles,
  LayoutGrid,
  List,
  Columns2,
  MessageSquareText,
  Handshake,
  type LucideIcon,
} from "lucide-react";

const REGISTRY: Record<string, LucideIcon> = {
  dashboard: LayoutDashboard,
  people: Users,
  sangat: UserRound,
  assign: ListChecks,
  attendance: ClipboardCheck,
  waitlist: Clock,
  visitors: Handshake,
  rotation: RotateCw,
  demand: BarChart3,
  reports: FileText,
  settings: Settings,
  search: Search,
  chevDown: ChevronDown,
  chevRight: ChevronRight,
  chevLeft: ChevronLeft,
  plus: Plus,
  bell: Bell,
  filter: Filter,
  download: Download,
  upload: Upload,
  qr: QrCode,
  phone: Phone,
  mail: Mail,
  mapPin: MapPin,
  calendar: Calendar,
  clock: Clock,
  check: Check,
  checkCircle: CheckCircle2,
  comment: MessageSquareText,
  x: X,
  dots: MoreHorizontal,
  edit: Pencil,
  star: Star,
  id: IdCard,
  globe: Globe,
  flag: Flag,
  arrowRight: ArrowRight,
  warning: TriangleAlert,
  sparkle: Sparkles,
  user: UserRound,
  grid: LayoutGrid,
  list: List,
  columns: Columns2,
  split: Columns2,
};

export type IconName = keyof typeof REGISTRY;

export function Icon({
  name,
  className,
  ...props
}: { name: string; className?: string } & React.SVGProps<SVGSVGElement>) {
  const Cmp = REGISTRY[name];
  if (!Cmp) return null;
  return <Cmp className={className} strokeWidth={1.8} {...props} />;
}
