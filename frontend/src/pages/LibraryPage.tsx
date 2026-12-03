import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useMemo, useState } from "react";

import {
  deleteTranslation,
  listLanguages,
  listNodes,
  listTranslations,
  updateTranslation,
} from "../api/client";
import { NewTranslationPanel } from "../features/library/NewTranslationPanel";
import { NodeSidebar, type NodeFilter } from "../features/library/NodeSidebar";
import { PaperList } from "../features/library/PaperList";

function isActive(status: string) {
  return !["completed", "failed"].includes(status);
}

export function LibraryPage() {
  const queryClient = useQueryClient();
  const [selectedNode, setSelectedNode] = useState<NodeFilter>({ kind: "all" });
  const [search, setSearch] = useState("");

  const languagesQuery = useQuery({ queryKey: ["languages"], queryFn: listLanguages });
  const nodesQuery = useQuery({ queryKey: ["nodes"], queryFn: listNodes });
  const translationsQuery = useQuery({
    queryKey: ["translations", selectedNode],
    queryFn: () =>
      listTranslations(
        selectedNode.kind === "node"
          ? { nodeId: selectedNode.id }
          : selectedNode.kind === "uncategorized"
            ? { uncategorized: true }
            : {},
      ),
    refetchInterval: (query) =>
      query.state.data?.some((paper) => isActive(paper.status)) ? 1500 : false,
  });

  const allTranslationsQuery = useQuery({
    queryKey: ["translations", "counts"],
    queryFn: () => listTranslations(),
    refetchInterval: (query) =>
      query.state.data?.some((paper) => isActive(paper.status)) ? 1500 : false,
  });

  const moveMutation = useMutation({
    mutationFn: ({ paperId, nodeId }: { paperId: string; nodeId: string | null }) =>
      updateTranslation(paperId, { node_id: nodeId }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["translations"] });
    },
  });
  const deleteMutation = useMutation({
    mutationFn: (paperId: string) => deleteTranslation(paperId),
    onSuccess: (_data, paperId) => {
      queryClient.removeQueries({ queryKey: ["translation", paperId] });
      queryClient.removeQueries({ queryKey: ["translation-markdown", paperId] });
      queryClient.invalidateQueries({ queryKey: ["translations"] });
    },
  });

  const counts = useMemo(() => {
    const result: Record<string, number> = {
      all: allTranslationsQuery.data?.length ?? 0,
      uncategorized:
        allTranslationsQuery.data?.filter((paper) => !paper.node_id).length ?? 0,
    };
    for (const paper of allTranslationsQuery.data ?? []) {
      if (paper.node_id) result[paper.node_id] = (result[paper.node_id] ?? 0) + 1;
    }
    return result;
  }, [allTranslationsQuery.data]);

  const visiblePapers = useMemo(() => {
    const papers = translationsQuery.data ?? [];
    const needle = search.trim().toLocaleLowerCase();
    if (!needle) return papers;
    return papers.filter((paper) => paper.title.toLocaleLowerCase().includes(needle));
  }, [search, translationsQuery.data]);

  return (
    <div className="library-layout">
      <NodeSidebar
        nodes={nodesQuery.data ?? []}
        selected={selectedNode}
        onSelect={setSelectedNode}
        counts={counts}
        onMovePaper={(paperId, nodeId) => moveMutation.mutate({ paperId, nodeId })}
      />

      <section className="library-content">
        <div className="library-heading">
          <div>
            <span className="eyebrow">论文工作台</span>
            <h1>论文翻译</h1>
          </div>
          <label className="paper-search">
            <Search size={16} />
            <input
              aria-label="搜索论文"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="搜索论文标题"
            />
          </label>
        </div>

        <NewTranslationPanel
          languages={languagesQuery.data ?? []}
          onCreated={() => {
            setSelectedNode({ kind: "all" });
            queryClient.invalidateQueries({ queryKey: ["translations"] });
          }}
        />

        <div className="list-section-heading">
          <h2>
            {selectedNode.kind === "all"
              ? "全部论文"
              : selectedNode.kind === "uncategorized"
                ? "未归类"
                : nodesQuery.data?.find((node) => node.id === selectedNode.id)?.name ??
                  "论文"}
          </h2>
          <span>{visiblePapers.length} 篇</span>
        </div>

        {translationsQuery.error ? (
          <div className="list-state empty">
            <strong>论文列表加载失败</strong>
            <span>{translationsQuery.error.message}</span>
          </div>
        ) : (
          <PaperList
            papers={visiblePapers}
            nodes={nodesQuery.data ?? []}
            loading={translationsQuery.isLoading}
            deletingPaperId={
              deleteMutation.isPending ? deleteMutation.variables ?? null : null
            }
            onDelete={(paper) => {
              const message =
                paper.status === "queued"
                  ? `确定取消《${paper.title}》的排队？已上传的 PDF 会一并删除。`
                  : `确定删除《${paper.title}》及其全部本地文件？此操作不可恢复。`;
              if (window.confirm(message)) {
                deleteMutation.mutate(paper.id);
              }
            }}
          />
        )}
        {(moveMutation.error || deleteMutation.error) && (
          <p className="form-error">
            {(moveMutation.error ?? deleteMutation.error)?.message}
          </p>
        )}
      </section>
    </div>
  );
}
