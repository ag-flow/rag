import { useId } from "react";
import { useTranslation } from "react-i18next";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import type { ConfigSchema, SchemaProperty, StrategyParams } from "@/lib/extraction.types";

interface Props {
  extractorSlug: string;
  schema: ConfigSchema;
  /** Valeurs explicites ; un réglage absent suit le défaut de l'extracteur. */
  values: StrategyParams;
  onChange: (values: StrategyParams) => void;
}

/** Formulaire bâti sur le schéma déclaré par l'extracteur. */
export function SchemaFields({ extractorSlug, schema, values, onChange }: Props) {
  const { t } = useTranslation("extraction");
  const properties = Object.entries(schema.properties ?? {});

  if (properties.length === 0) {
    return <p className="text-sm text-slate-500">{t("form.no_settings")}</p>;
  }

  return (
    <fieldset className="space-y-3 rounded-md border border-slate-200 p-3">
      <legend className="px-1 text-sm font-medium text-slate-900">{t("form.settings")}</legend>
      {properties.map(([name, property]) => {
        const key = `params.${extractorSlug}.${name}`;
        return (
          <SchemaField
            key={name}
            label={t(`${key}.label`, { defaultValue: property.title ?? name })}
            help={t(`${key}.help`, { defaultValue: property.description ?? "" })}
            property={property}
            // Un champ vidé reste vide à l'écran : la clé existe, à undefined, et
            // disparaît du JSON envoyé — le défaut s'applique alors.
            value={name in values ? values[name] : property.default}
            onChange={(value) => onChange({ ...values, [name]: value })}
          />
        );
      })}
    </fieldset>
  );
}

interface FieldProps {
  label: string;
  help: string;
  property: SchemaProperty;
  value: unknown;
  onChange: (value: unknown) => void;
}

function SchemaField({ label, help, property, value, onChange }: FieldProps) {
  const { t } = useTranslation("extraction");
  const id = useId();
  const isNumber = property.type === "integer" || property.type === "number";

  if (property.type === "boolean") {
    return (
      <div>
        <div className="flex items-center gap-2">
          <Switch id={id} checked={value === true} onCheckedChange={onChange} />
          <Label htmlFor={id}>{label}</Label>
        </div>
        {help && <p className="mt-1 text-xs text-slate-500">{help}</p>}
      </div>
    );
  }
  if (!isNumber && property.type !== "string") {
    return <p className="text-xs text-slate-500">{t("form.unsupported", { name: label })}</p>;
  }
  return (
    <div className="space-y-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type={isNumber ? "number" : "text"}
        min={property.minimum}
        max={property.maximum}
        step={property.type === "integer" ? 1 : "any"}
        placeholder={String(property.default ?? "")}
        value={String(value ?? "")}
        onChange={(event) => {
          const raw = event.target.value;
          if (raw === "") onChange(undefined);
          else onChange(isNumber ? Number(raw) : raw);
        }}
      />
      {help && <p className="text-xs text-slate-500">{help}</p>}
    </div>
  );
}
