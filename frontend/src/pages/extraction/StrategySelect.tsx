import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { StrategyOption } from "./strategies";

const EMPTY = "__empty__"; // Radix refuse une valeur d'option vide

interface Props {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: StrategyOption[];
  emptyLabel: string;
  disabled?: boolean | undefined;
}

/** Liste facultative : "" représente l'absence de choix. */
export function StrategySelect({ label, value, onChange, options, emptyLabel, disabled }: Props) {
  return (
    <div className="space-y-1.5">
      <Label>{label}</Label>
      <Select
        value={value || EMPTY}
        onValueChange={(next) => onChange(next === EMPTY ? "" : next)}
        disabled={disabled ?? false}
      >
        <SelectTrigger aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={EMPTY}>{emptyLabel}</SelectItem>
          {options.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
