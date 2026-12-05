interface PdfReaderProps {
  paperId: string;
  page?: number | null;
}

export function PdfReader({ paperId, page }: PdfReaderProps) {
  const source = `/api/translations/${paperId}/source.pdf`;
  return (
    <div className="pdf-reader">
      <iframe
        title="原文 PDF"
        src={page ? `${source}#page=${page}` : source}
      />
    </div>
  );
}
