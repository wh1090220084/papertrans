import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Folder, FolderPlus, Inbox, Layers3, Pencil, Trash2 } from "lucide-react";
import { FormEvent, useState } from "react";

import { createNode, deleteNode, renameNode } from "../../api/client";
import type { LibraryNode } from "../../api/types";

export type NodeFilter =
  | { kind: "all" }
  | { kind: "uncategorized" }
  | { kind: "node"; id: string };

interface NodeSidebarProps {
  nodes: LibraryNode[];
  selected: NodeFilter;
  onSelect: (filter: NodeFilter) => void;
  counts: Record<string, number>;
  onMovePaper: (paperId: string, nodeId: string | null) => void;
}

export function NodeSidebar({
  nodes,
  selected,
  onSelect,
  counts,
  onMovePaper,
}: NodeSidebarProps) {
  const queryClient = useQueryClient();
  const [newName, setNewName] = useState("");
  const createMutation = useMutation({
    mutationFn: createNode,
    onSuccess: () => {
      setNewName("");
      queryClient.invalidateQueries({ queryKey: ["nodes"] });
    },
  });
  const renameMutation = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) => renameNode(id, name),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["nodes"] }),
  });
  const deleteMutation = useMutation({
    mutationFn: deleteNode,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["nodes"] });
      queryClient.invalidateQueries({ queryKey: ["translations"] });
      onSelect({ kind: "all" });
    },
  });

  const addNode = (event: FormEvent) => {
    event.preventDefault();
    if (newName.trim()) createMutation.mutate(newName.trim());
  };

  const isSelected = (filter: NodeFilter) => {
    if (selected.kind !== filter.kind) return false;
    return filter.kind !== "node" || selected.kind !== "node" || selected.id === filter.id;
  };

  return (
    <aside className="node-sidebar" aria-label="论文节点">
      <div className="sidebar-title">
        <span>论文列表</span>
        <Layers3 size={16} />
      </div>
      <button
        type="button"
        className={`node-item ${isSelected({ kind: "all" }) ? "active" : ""}`}
        onClick={() => onSelect({ kind: "all" })}
      >
        <Layers3 size={16} />
        <span>全部论文</span>
        <strong>{counts.all ?? 0}</strong>
      </button>
      <button
        data-testid="node-uncategorized"
        type="button"
        className={`node-item ${isSelected({ kind: "uncategorized" }) ? "active" : ""}`}
        onClick={() => onSelect({ kind: "uncategorized" })}
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault();
          const paperId = event.dataTransfer.getData("text/plain");
          if (paperId) onMovePaper(paperId, null);
        }}
      >
        <Inbox size={16} />
        <span>未归类</span>
        <strong>{counts.uncategorized ?? 0}</strong>
      </button>

      <div className="node-divider">
        <span>自定义节点</span>
      </div>
      <div className="node-list">
        {nodes.map((node) => (
          <div
            key={node.id}
            data-testid={`node-${node.id}`}
            className={`node-item node-custom ${isSelected({ kind: "node", id: node.id }) ? "active" : ""}`}
            onClick={() => onSelect({ kind: "node", id: node.id })}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault();
              const paperId = event.dataTransfer.getData("text/plain");
              if (paperId) onMovePaper(paperId, node.id);
            }}
          >
            <Folder size={16} />
            <span>{node.name}</span>
            <strong>{counts[node.id] ?? 0}</strong>
            <span className="node-actions">
              <button
                type="button"
                title="重命名节点"
                aria-label={`重命名${node.name}`}
                onClick={(event) => {
                  event.stopPropagation();
                  const name = window.prompt("节点名称", node.name)?.trim();
                  if (name) renameMutation.mutate({ id: node.id, name });
                }}
              >
                <Pencil size={13} />
              </button>
              <button
                type="button"
                title="删除节点"
                aria-label={`删除${node.name}`}
                onClick={(event) => {
                  event.stopPropagation();
                  if (window.confirm(`删除节点“${node.name}”？论文将移入未归类。`)) {
                    deleteMutation.mutate(node.id);
                  }
                }}
              >
                <Trash2 size={13} />
              </button>
            </span>
          </div>
        ))}
      </div>

      <form className="add-node-form" onSubmit={addNode}>
        <FolderPlus size={16} />
        <input
          aria-label="新节点名称"
          value={newName}
          onChange={(event) => setNewName(event.target.value)}
          placeholder="增加节点"
        />
        <button type="submit" aria-label="添加节点" disabled={!newName.trim()}>
          <PlusIcon />
        </button>
      </form>
      {createMutation.error && <p className="sidebar-error">{createMutation.error.message}</p>}
    </aside>
  );
}

function PlusIcon() {
  return <span aria-hidden="true">+</span>;
}
