interface PdfReaderProps {
  paperId: string;
}

export function PdfReader({ paperId }: PdfReaderProps) {
  return (
    <div className="pdf-reader">
      <iframe
        title="原文 PDF"
        src={`/api/translations/${paperId}/source.pdf`}
      />
    </div>
  );
}
