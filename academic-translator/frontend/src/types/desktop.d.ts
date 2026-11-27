interface DesktopPdfFile {
  name: string;
  bytes: Uint8Array;
  lastModified: number;
}

interface AcademicDesktopBridge {
  readonly platform: string;
  pickPdf(): Promise<DesktopPdfFile | null>;
  onOpenPdf(callback: (file: DesktopPdfFile) => void): () => void;
}

interface Window {
  academicDesktop?: AcademicDesktopBridge;
}
