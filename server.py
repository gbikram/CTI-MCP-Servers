from mcp.server.fastmcp import FastMCP
from pycti import OpenCTIApiClient
from datetime import datetime, timedelta
import os

mcp = FastMCP("OpenCTI MCP")

OPENCTI_URL = os.getenv("OPENCTI_URL", "http://localhost:8080")
OPENCTI_API_KEY = os.getenv("OPENCTI_API_KEY", "")
OPENCTI_VERIFY_SSL = os.getenv("OPENCTI_VERIFY_SSL", "true").lower() == "true"


def get_client():
    return OpenCTIApiClient(OPENCTI_URL, OPENCTI_API_KEY, ssl_verify=OPENCTI_VERIFY_SSL)


def fetch_stix_objects(client, stix_type, created_since):
    query = """
    query SearchStixObjects($types: [String], $filters: [StixObjectFiltering], $pagination: StixObjectPagination) {
        searchStixObjects(types: $types, filters: $filters, pagination: $pagination) {
            edges {
                node {
                    id
                    entity_type
                    name
                    description
                    created
                    modified
                    ... on Incident {
                        first_seen
                        last_seen
                        objective
                    }
                    ... on Report {
                        published
                        report_types
                        objects {
                            edges {
                                node {
                                    id
                                    entity_type
                                    name
                                }
                            }
                        }
                    }
                }
            }
            pageInfo {
                hasNextPage
                endCursor
            }
        }
    }
    """
    
    filters = [
        {"key": "created_at", "values": [created_since.strftime("%Y-%m-%dT%H:%M:%S+00:00")], "operator": "gte"}
    ]
    
    variables = {
        "types": [stix_type],
        "filters": filters,
        "pagination": {"limit": 100}
    }
    
    results = []
    has_next = True
    cursor = None
    
    while has_next:
        if cursor:
            variables["pagination"]["after"] = cursor
        
        response = client.stix_domain_objects.stix_domain_objects_query(query, variables)
        
        edges = response.get("data", {}).get("searchStixObjects", {}).get("edges", [])
        page_info = response.get("data", {}).get("searchStixObjects", {}).get("pageInfo", {})
        
        for edge in edges:
            results.append(edge["node"])
        
        has_next = page_info.get("hasNextPage", False)
        cursor = page_info.get("endCursor")
    
    return results


def fetch_relations(client, object_ids):
    if not object_ids:
        return []
    
    query = """
    query SearchStixRelationships($filters: [StixObjectFiltering], $pagination: StixObjectPagination) {
        searchStixRelationships(filters: $filters, pagination: $pagination) {
            edges {
                node {
                    id
                    entity_type
                    relationship_type
                    description
                    created
                    from {
                        id
                        entity_type
                        name
                    }
                    to {
                        id
                        entity_type
                        name
                    }
                }
            }
            pageInfo {
                hasNextPage
                endCursor
            }
        }
    }
    """
    
    filters = [
        {"key": "fromId", "values": object_ids, "operator": "or"},
        {"key": "toId", "values": object_ids, "operator": "or"}
    ]
    
    variables = {
        "filters": filters,
        "pagination": {"limit": 200}
    }
    
    results = []
    has_next = True
    cursor = None
    
    while has_next:
        if cursor:
            variables["pagination"]["after"] = cursor
        
        response = client.stix_relationship.stix_relationships_query(query, variables)
        
        edges = response.get("data", {}).get("searchStixRelationships", {}).get("edges", [])
        page_info = response.get("data", {}).get("searchStixRelationships", {}).get("pageInfo", {})
        
        for edge in edges:
            results.append(edge["node"])
        
        has_next = page_info.get("hasNextPage", False)
        cursor = page_info.get("endCursor")
    
    return results


def summarize_incidents(client, incidents, relations):
    summary = {
        "total_count": len(incidents),
        "incidents": [],
        "relation_summary": {
            "total_relations": len(relations),
            "by_type": {}
        }
    }
    
    for incident in incidents:
        incident_summary = {
            "id": incident.get("id"),
            "name": incident.get("name"),
            "description": incident.get("description", "")[:200],
            "created": incident.get("created"),
            "modified": incident.get("modified"),
            "first_seen": incident.get("first_seen"),
            "last_seen": incident.get("last_seen"),
            "objective": incident.get("objective"),
            "related_relations": []
        }
        
        incident_id = incident.get("id")
        for rel in relations:
            if rel.get("from", {}).get("id") == incident_id or rel.get("to", {}).get("id") == incident_id:
                incident_summary["related_relations"].append({
                    "type": rel.get("relationship_type"),
                    "direction": "outgoing" if rel.get("from", {}).get("id") == incident_id else "incoming",
                    "target": rel.get("to", {}).get("name") if rel.get("from", {}).get("id") == incident_id else rel.get("from", {}).get("name"),
                    "target_type": rel.get("to", {}).get("entity_type") if rel.get("from", {}).get("id") == incident_id else rel.get("from", {}).get("entity_type")
                })
        
        summary["incidents"].append(incident_summary)
    
    for rel in relations:
        rel_type = rel.get("relationship_type", "unknown")
        summary["relation_summary"]["by_type"][rel_type] = summary["relation_summary"]["by_type"].get(rel_type, 0) + 1
    
    return summary


def summarize_reports(client, reports, relations):
    summary = {
        "total_count": len(reports),
        "reports": [],
        "relation_summary": {
            "total_relations": len(relations),
            "by_type": {}
        }
    }
    
    for report in reports:
        objects = report.get("objects", {}).get("edges", [])
        report_summary = {
            "id": report.get("id"),
            "name": report.get("name"),
            "description": report.get("description", "")[:200] if report.get("description") else "",
            "created": report.get("created"),
            "modified": report.get("modified"),
            "published": report.get("published"),
            "report_types": report.get("report_types", []),
            "objects_count": len(objects),
            "objects": [{"id": obj.get("node", {}).get("id"), "type": obj.get("node", {}).get("entity_type"), "name": obj.get("node", {}).get("name")} for obj in objects[:10]],
            "related_relations": []
        }
        
        report_id = report.get("id")
        for rel in relations:
            if rel.get("from", {}).get("id") == report_id or rel.get("to", {}).get("id") == report_id:
                report_summary["related_relations"].append({
                    "type": rel.get("relationship_type"),
                    "direction": "outgoing" if rel.get("from", {}).get("id") == report_id else "incoming",
                    "target": rel.get("to", {}).get("name") if rel.get("from", {}).get("id") == report_id else rel.get("from", {}).get("name"),
                    "target_type": rel.get("to", {}).get("entity_type") if rel.get("from", {}).get("id") == report_id else rel.get("from", {}).get("entity_type")
                })
        
        summary["reports"].append(report_summary)
    
    for rel in relations:
        rel_type = rel.get("relationship_type", "unknown")
        summary["relation_summary"]["by_type"][rel_type] = summary["relation_summary"]["by_type"].get(rel_type, 0) + 1
    
    return summary


@mcp.tool()
def summarize_incidents_24hrs():
    """
    Fetch Incident SDOs created within the past 24 hours, their relations (SROs),
    and provide a summary of all information.
    """
    created_since = datetime.utcnow() - timedelta(hours=24)
    
    client = get_client()
    
    incidents = fetch_stix_objects(client, "Incident", created_since)
    
    incident_ids = [inc.get("id") for inc in incidents]
    relations = fetch_relations(client, incident_ids)
    
    summary = summarize_incidents(client, incidents, relations)
    
    return summary


@mcp.tool()
def summarize_reports_24hrs():
    """
    Fetch Report SDOs created within the past 24 hours, their relations (SROs),
    and provide a summary of all information.
    """
    created_since = datetime.utcnow() - timedelta(hours=24)
    
    client = get_client()
    
    reports = fetch_stix_objects(client, "Report", created_since)
    
    report_ids = [rep.get("id") for rep in reports]
    relations = fetch_relations(client, report_ids)
    
    summary = summarize_reports(client, reports, relations)
    
    return summary


if __name__ == "__main__":
    mcp.run()