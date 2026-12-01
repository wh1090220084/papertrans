from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.models import Node
from app.schemas.node import NodeRead, NodeWrite

router = APIRouter(prefix="/nodes", tags=["nodes"])


@router.get("", response_model=list[NodeRead])
def list_nodes(session: Session = Depends(get_session)) -> list[Node]:
    return list(session.scalars(select(Node).order_by(Node.created_at, Node.name)))


@router.post("", response_model=NodeRead, status_code=status.HTTP_201_CREATED)
def create_node(payload: NodeWrite, session: Session = Depends(get_session)) -> Node:
    node = Node(name=payload.name)
    session.add(node)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": "node_exists", "message": "节点名称已存在"}) from exc
    session.refresh(node)
    return node


@router.patch("/{node_id}", response_model=NodeRead)
def rename_node(node_id: str, payload: NodeWrite, session: Session = Depends(get_session)) -> Node:
    node = session.get(Node, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail={"code": "node_not_found", "message": "节点不存在"})
    node.name = payload.name
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": "node_exists", "message": "节点名称已存在"}) from exc
    session.refresh(node)
    return node


@router.delete("/{node_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_node(node_id: str, session: Session = Depends(get_session)) -> Response:
    node = session.get(Node, node_id)
    if node is None:
        raise HTTPException(status_code=404, detail={"code": "node_not_found", "message": "节点不存在"})
    session.delete(node)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
