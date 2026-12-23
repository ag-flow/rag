import { useId, useState, type DragEvent } from "react";
import { Upload } from "lucide-react";
import { cn } from "@/lib/utils";

interface Props {
  label: string;
  hint?: string;
  /** Extensions proposées par le sélecteur, avec leur point. */
  accept: string[];
  file: File | null;
  onSelect: (file: File) => void;
}

/** Sélection d'un fichier au clic, au clavier ou par glisser-déposer. */
export function FileDropZone({ label, hint, accept, file, onSelect }: Props) {
  const inputId = useId();
  const [over, setOver] = useState(false);

  function handleDrop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    const dropped = event.dataTransfer.files[0];
    if (dropped) onSelect(dropped);
  }

  return (
    <label
      htmlFor={inputId}
      onDragOver={(event) => {
        event.preventDefault();
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={handleDrop}
      className={cn(
        "flex cursor-pointer flex-col items-center gap-1 rounded-md border border-dashed p-6 text-center text-sm focus-within:ring-2 focus-within:ring-ring",
        over ? "border-primary bg-slate-100" : "border-slate-300 bg-white hover:bg-slate-50",
      )}
    >
      <Upload className="h-5 w-5 text-slate-500" aria-hidden="true" />
      <span className="font-medium text-slate-900">{file ? file.name : label}</span>
      {hint && <span className="text-xs text-slate-500">{hint}</span>}
      <input
        id={inputId}
        type="file"
        aria-label={label}
        className="sr-only"
        accept={accept.join(",")}
        onChange={(event) => {
          const selected = event.target.files?.[0];
          if (selected) onSelect(selected);
          // Sans remise à zéro, choisir deux fois le même fichier ne déclenche rien.
          event.target.value = "";
        }}
      />
    </label>
  );
}
