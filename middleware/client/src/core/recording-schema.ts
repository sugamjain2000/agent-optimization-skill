/** Generated from CompanionRecordingV1.model_json_schema(by_alias=True).
 * Source: Agent Assist Demo Console's middleware/gateway/src/companion_gateway/
 * calls/recording.py and events/models.py. Its frontend/src/kit-consumer tests
 * compare this portable schema with those application-owned DTOs.
 */
export const recordingSchema = {
  "$defs": {
    "BlackboardUpdateEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "blackboard_update",
          "default": "blackboard_update",
          "title": "Type",
          "type": "string"
        },
        "variables": {
          "additionalProperties": {
            "type": "string"
          },
          "minProperties": 1,
          "title": "Variables",
          "type": "object"
        }
      },
      "required": [
        "variables"
      ],
      "title": "BlackboardUpdateEventPayload",
      "type": "object"
    },
    "CitationPart": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "citation",
          "default": "citation",
          "title": "Type",
          "type": "string"
        },
        "title": {
          "maxLength": 500,
          "minLength": 1,
          "title": "Title",
          "type": "string"
        },
        "uri": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Uri"
        },
        "snippet": {
          "anyOf": [
            {
              "maxLength": 8000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Snippet"
        },
        "sourceKind": {
          "anyOf": [
            {
              "enum": [
                "web",
                "document"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Sourcekind"
        }
      },
      "required": [
        "title"
      ],
      "title": "CitationPart",
      "type": "object"
    },
    "CompanionEvent": {
      "additionalProperties": false,
      "description": "One ordered, privacy-safe ``companion_event_v1`` envelope.",
      "properties": {
        "schemaVersion": {
          "const": "companion_event_v1",
          "default": "companion_event_v1",
          "title": "Schemaversion",
          "type": "string"
        },
        "eventId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Eventid",
          "type": "string"
        },
        "conversationId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Conversationid",
          "type": "string"
        },
        "sequence": {
          "minimum": 1,
          "title": "Sequence",
          "type": "integer"
        },
        "occurredAt": {
          "format": "date-time",
          "title": "Occurredat",
          "type": "string"
        },
        "kind": {
          "maxLength": 80,
          "pattern": "^(conversation\\.state|participant\\.media|message\\.upsert|companion\\.surface\\.upsert|translation|operation\\.update|operator\\.inquiry|workflow\\.update|gate\\.pending|tool\\.execution|(host|custom)\\.[a-z0-9_.-]+)$",
          "title": "Kind",
          "type": "string"
        },
        "payload": {
          "discriminator": {
            "mapping": {
              "blackboard_update": "#/$defs/BlackboardUpdateEventPayload",
              "companion_message": "#/$defs/CompanionMessageEventPayload",
              "companion_status": "#/$defs/CompanionStatusEventPayload",
              "conversation_state": "#/$defs/ConversationStateEventPayload",
              "gate_pending": "#/$defs/GatePendingEventPayload",
              "host_delivery_failure": "#/$defs/HostDeliveryFailureEventPayload",
              "host_feedback": "#/$defs/HostFeedbackEventPayload",
              "human_message": "#/$defs/HumanMessageEventPayload",
              "operation_update": "#/$defs/OperationUpdateEventPayload",
              "operator_inquiry": "#/$defs/OperatorInquiryEventPayload",
              "participant_media": "#/$defs/ParticipantMediaEventPayload",
              "proactive_guidance": "#/$defs/ProactiveGuidanceEventPayload",
              "sentiment": "#/$defs/SentimentEventPayload",
              "smart_reply": "#/$defs/SmartReplyEventPayload",
              "summary": "#/$defs/SummaryEventPayload",
              "tool_execution": "#/$defs/ToolExecutionEventPayload",
              "translation": "#/$defs/TranslationEventPayload",
              "workflow_state": "#/$defs/WorkflowStateEventPayload"
            },
            "propertyName": "type"
          },
          "oneOf": [
            {
              "$ref": "#/$defs/ConversationStateEventPayload"
            },
            {
              "$ref": "#/$defs/ParticipantMediaEventPayload"
            },
            {
              "$ref": "#/$defs/HumanMessageEventPayload"
            },
            {
              "$ref": "#/$defs/CompanionMessageEventPayload"
            },
            {
              "$ref": "#/$defs/ProactiveGuidanceEventPayload"
            },
            {
              "$ref": "#/$defs/CompanionStatusEventPayload"
            },
            {
              "$ref": "#/$defs/SmartReplyEventPayload"
            },
            {
              "$ref": "#/$defs/SentimentEventPayload"
            },
            {
              "$ref": "#/$defs/SummaryEventPayload"
            },
            {
              "$ref": "#/$defs/TranslationEventPayload"
            },
            {
              "$ref": "#/$defs/WorkflowStateEventPayload"
            },
            {
              "$ref": "#/$defs/GatePendingEventPayload"
            },
            {
              "$ref": "#/$defs/ToolExecutionEventPayload"
            },
            {
              "$ref": "#/$defs/BlackboardUpdateEventPayload"
            },
            {
              "$ref": "#/$defs/OperatorInquiryEventPayload"
            },
            {
              "$ref": "#/$defs/OperationUpdateEventPayload"
            },
            {
              "$ref": "#/$defs/HostFeedbackEventPayload"
            },
            {
              "$ref": "#/$defs/HostDeliveryFailureEventPayload"
            }
          ],
          "title": "Payload"
        }
      },
      "required": [
        "eventId",
        "conversationId",
        "sequence",
        "occurredAt",
        "kind",
        "payload"
      ],
      "title": "CompanionEvent",
      "type": "object"
    },
    "CompanionMessageEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "companion_message",
          "default": "companion_message",
          "title": "Type",
          "type": "string"
        },
        "messageId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Messageid",
          "type": "string"
        },
        "role": {
          "const": "companion",
          "default": "companion",
          "title": "Role",
          "type": "string"
        },
        "parts": {
          "items": {
            "discriminator": {
              "mapping": {
                "citation": "#/$defs/CitationPart",
                "text": "#/$defs/TextPart"
              },
              "propertyName": "type"
            },
            "oneOf": [
              {
                "$ref": "#/$defs/TextPart"
              },
              {
                "$ref": "#/$defs/CitationPart"
              }
            ]
          },
          "maxItems": 50,
          "minItems": 1,
          "title": "Parts",
          "type": "array"
        },
        "operationId": {
          "anyOf": [
            {
              "maxLength": 128,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Operationid"
        },
        "toolExecutions": {
          "items": {
            "$ref": "#/$defs/ToolExecutionRecordPayload"
          },
          "maxItems": 20,
          "title": "Toolexecutions",
          "type": "array"
        }
      },
      "required": [
        "messageId",
        "parts"
      ],
      "title": "CompanionMessageEventPayload",
      "type": "object"
    },
    "CompanionStatusEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "companion_status",
          "default": "companion_status",
          "title": "Type",
          "type": "string"
        },
        "stage": {
          "enum": [
            "proactive",
            "reactive",
            "summary",
            "tool",
            "correlation"
          ],
          "title": "Stage",
          "type": "string"
        },
        "state": {
          "enum": [
            "unavailable",
            "failed",
            "unsupported",
            "truncated"
          ],
          "title": "State",
          "type": "string"
        },
        "code": {
          "maxLength": 80,
          "minLength": 1,
          "title": "Code",
          "type": "string"
        },
        "message": {
          "anyOf": [
            {
              "maxLength": 500,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Message"
        }
      },
      "required": [
        "stage",
        "state",
        "code"
      ],
      "title": "CompanionStatusEventPayload",
      "type": "object"
    },
    "ConfirmationGatePayload": {
      "additionalProperties": false,
      "description": "Kit ``ConfirmationGate``. ``parameter_summary`` is the\nserver-projected, bounded key\u2192value view \u2014 never raw tool arguments\n(G2).",
      "properties": {
        "id": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Id",
          "type": "string"
        },
        "gateId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Gateid",
          "type": "string"
        },
        "executionId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Executionid",
          "type": "string"
        },
        "actionDescription": {
          "maxLength": 4000,
          "minLength": 1,
          "title": "Actiondescription",
          "type": "string"
        },
        "parameterSummary": {
          "additionalProperties": {
            "type": "string"
          },
          "title": "Parametersummary",
          "type": "object"
        },
        "riskLevel": {
          "anyOf": [
            {
              "enum": [
                "LOW",
                "MEDIUM",
                "HIGH"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Risklevel"
        },
        "status": {
          "enum": [
            "PENDING",
            "CONFIRMED",
            "REJECTED"
          ],
          "title": "Status",
          "type": "string"
        },
        "timestamp": {
          "format": "date-time",
          "title": "Timestamp",
          "type": "string"
        }
      },
      "required": [
        "id",
        "gateId",
        "executionId",
        "actionDescription",
        "status",
        "timestamp"
      ],
      "title": "ConfirmationGatePayload",
      "type": "object"
    },
    "ConversationStateEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "conversation_state",
          "default": "conversation_state",
          "title": "Type",
          "type": "string"
        },
        "stage": {
          "enum": [
            "starting",
            "active_text",
            "active_voice",
            "ending",
            "ended",
            "failed"
          ],
          "title": "Stage",
          "type": "string"
        },
        "modality": {
          "anyOf": [
            {
              "enum": [
                "text",
                "voice"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Modality"
        },
        "failureCode": {
          "anyOf": [
            {
              "maxLength": 80,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Failurecode"
        }
      },
      "required": [
        "stage"
      ],
      "title": "ConversationStateEventPayload",
      "type": "object"
    },
    "GatePendingEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "gate_pending",
          "default": "gate_pending",
          "title": "Type",
          "type": "string"
        },
        "gate": {
          "$ref": "#/$defs/ConfirmationGatePayload"
        }
      },
      "required": [
        "gate"
      ],
      "title": "GatePendingEventPayload",
      "type": "object"
    },
    "HostDeliveryFailureEventPayload": {
      "additionalProperties": false,
      "description": "Host notice when a persisted message failed provider delivery.",
      "properties": {
        "type": {
          "const": "host_delivery_failure",
          "default": "host_delivery_failure",
          "title": "Type",
          "type": "string"
        },
        "messageId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Messageid",
          "type": "string"
        },
        "failureStatus": {
          "maximum": 599,
          "minimum": 400,
          "title": "Failurestatus",
          "type": "integer"
        },
        "failureCode": {
          "maxLength": 80,
          "minLength": 1,
          "title": "Failurecode",
          "type": "string"
        }
      },
      "required": [
        "messageId",
        "failureStatus",
        "failureCode"
      ],
      "title": "HostDeliveryFailureEventPayload",
      "type": "object"
    },
    "HostFeedbackEventPayload": {
      "additionalProperties": false,
      "description": "Agent-only host echo; no note, principal, or provider metadata.",
      "properties": {
        "type": {
          "const": "host_feedback",
          "default": "host_feedback",
          "title": "Type",
          "type": "string"
        },
        "feedbackId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Feedbackid",
          "type": "string"
        },
        "suggestionId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Suggestionid",
          "type": "string"
        },
        "rating": {
          "enum": [
            "HELPFUL",
            "UNHELPFUL",
            "CLICKED_AND_COPIED",
            "DISMISSED"
          ],
          "title": "Rating",
          "type": "string"
        },
        "reasonCode": {
          "anyOf": [
            {
              "enum": [
                "INCORRECT_POLICY",
                "OUTDATED_INFO",
                "IRRELEVANT",
                "INAPPROPRIATE",
                "TOO_SLOW",
                "WRONG_SOP_STEP"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Reasoncode"
        },
        "sequence": {
          "minimum": 1,
          "title": "Sequence",
          "type": "integer"
        }
      },
      "required": [
        "feedbackId",
        "suggestionId",
        "rating",
        "sequence"
      ],
      "title": "HostFeedbackEventPayload",
      "type": "object"
    },
    "HumanMessageEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "human_message",
          "default": "human_message",
          "title": "Type",
          "type": "string"
        },
        "messageId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Messageid",
          "type": "string"
        },
        "authorRole": {
          "enum": [
            "end_user",
            "human_agent"
          ],
          "title": "Authorrole",
          "type": "string"
        },
        "text": {
          "maxLength": 4000,
          "minLength": 1,
          "title": "Text",
          "type": "string"
        }
      },
      "required": [
        "messageId",
        "authorRole",
        "text"
      ],
      "title": "HumanMessageEventPayload",
      "type": "object"
    },
    "InstructionSourcePayload": {
      "additionalProperties": false,
      "properties": {
        "condition": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Condition"
        },
        "actions": {
          "items": {
            "type": "string"
          },
          "maxItems": 50,
          "title": "Actions",
          "type": "array"
        },
        "playbookName": {
          "anyOf": [
            {
              "maxLength": 500,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Playbookname"
        },
        "ruleId": {
          "anyOf": [
            {
              "maxLength": 128,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Ruleid"
        },
        "stepIndex": {
          "anyOf": [
            {
              "minimum": 0,
              "type": "integer"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Stepindex"
        }
      },
      "title": "InstructionSourcePayload",
      "type": "object"
    },
    "KnowledgeSourcePayload": {
      "additionalProperties": false,
      "description": "A grounding source exactly as the wire carries it (title/uri/snippet\nfrom grounding chunks). Provenance/approval vocabulary was never wire\ntruth (G13); demo-data disclaimers are portal chrome.",
      "properties": {
        "title": {
          "maxLength": 500,
          "minLength": 1,
          "title": "Title",
          "type": "string"
        },
        "uri": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Uri"
        },
        "sourceKind": {
          "anyOf": [
            {
              "enum": [
                "web",
                "document"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Sourcekind"
        },
        "snippets": {
          "items": {
            "type": "string"
          },
          "maxItems": 20,
          "title": "Snippets",
          "type": "array"
        }
      },
      "required": [
        "title"
      ],
      "title": "KnowledgeSourcePayload",
      "type": "object"
    },
    "OperationUpdateEventPayload": {
      "additionalProperties": false,
      "description": "Reactive-operation lifecycle (``operation.update``), kit-canonical\nsince G15. The question travels on the inquiry, not here.",
      "properties": {
        "type": {
          "const": "operation_update",
          "default": "operation_update",
          "title": "Type",
          "type": "string"
        },
        "operationId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Operationid",
          "type": "string"
        },
        "state": {
          "enum": [
            "submitted",
            "waiting",
            "completed",
            "failed"
          ],
          "title": "State",
          "type": "string"
        },
        "question": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Question"
        },
        "errorMessage": {
          "anyOf": [
            {
              "maxLength": 2000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Errormessage"
        }
      },
      "required": [
        "operationId",
        "state"
      ],
      "title": "OperationUpdateEventPayload",
      "type": "object"
    },
    "OperatorInquiryEventPayload": {
      "additionalProperties": false,
      "description": "The operator's reactive question (``operator.inquiry``), replayable\non the stream since kit gap G15 closed.",
      "properties": {
        "type": {
          "const": "operator_inquiry",
          "default": "operator_inquiry",
          "title": "Type",
          "type": "string"
        },
        "inquiryId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Inquiryid",
          "type": "string"
        },
        "question": {
          "maxLength": 4000,
          "minLength": 1,
          "title": "Question",
          "type": "string"
        },
        "operationId": {
          "anyOf": [
            {
              "maxLength": 128,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Operationid"
        },
        "occurredAt": {
          "anyOf": [
            {
              "format": "date-time",
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Occurredat"
        }
      },
      "required": [
        "inquiryId",
        "question"
      ],
      "title": "OperatorInquiryEventPayload",
      "type": "object"
    },
    "ParticipantMediaEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "participant_media",
          "default": "participant_media",
          "title": "Type",
          "type": "string"
        },
        "speaker": {
          "enum": [
            "CALLER",
            "ADVOCATE"
          ],
          "title": "Speaker",
          "type": "string"
        },
        "state": {
          "enum": [
            "connecting",
            "live",
            "muted",
            "closed"
          ],
          "title": "State",
          "type": "string"
        },
        "muted": {
          "title": "Muted",
          "type": "boolean"
        }
      },
      "required": [
        "speaker",
        "state",
        "muted"
      ],
      "title": "ParticipantMediaEventPayload",
      "type": "object"
    },
    "ProactiveGuidanceEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "proactive_guidance",
          "default": "proactive_guidance",
          "title": "Type",
          "type": "string"
        },
        "guidanceId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Guidanceid",
          "type": "string"
        },
        "contentId": {
          "anyOf": [
            {
              "maxLength": 128,
              "minLength": 1,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Contentid"
        },
        "title": {
          "maxLength": 500,
          "minLength": 1,
          "title": "Title",
          "type": "string"
        },
        "suggestedReply": {
          "anyOf": [
            {
              "$ref": "#/$defs/SuggestedReplyPayload"
            },
            {
              "type": "null"
            }
          ],
          "default": null
        },
        "suggestedAction": {
          "anyOf": [
            {
              "$ref": "#/$defs/SuggestedActionPayload"
            },
            {
              "type": "null"
            }
          ],
          "default": null
        },
        "instructionSource": {
          "anyOf": [
            {
              "$ref": "#/$defs/InstructionSourcePayload"
            },
            {
              "type": "null"
            }
          ],
          "default": null
        },
        "knowledgeSources": {
          "items": {
            "$ref": "#/$defs/KnowledgeSourcePayload"
          },
          "maxItems": 50,
          "title": "Knowledgesources",
          "type": "array"
        },
        "suggestedQuestions": {
          "items": {
            "$ref": "#/$defs/SuggestedQuestionPayload"
          },
          "maxItems": 50,
          "title": "Suggestedquestions",
          "type": "array"
        },
        "workflowState": {
          "anyOf": [
            {
              "$ref": "#/$defs/WorkflowStatePayload"
            },
            {
              "type": "null"
            }
          ],
          "default": null
        },
        "toolExecutions": {
          "items": {
            "$ref": "#/$defs/ToolExecutionRecordPayload"
          },
          "maxItems": 20,
          "title": "Toolexecutions",
          "type": "array"
        }
      },
      "required": [
        "guidanceId",
        "title"
      ],
      "title": "ProactiveGuidanceEventPayload",
      "type": "object"
    },
    "RecordingCheckpoint": {
      "additionalProperties": false,
      "properties": {
        "id": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Id",
          "type": "string"
        },
        "title": {
          "maxLength": 500,
          "minLength": 1,
          "title": "Title",
          "type": "string"
        },
        "afterSequence": {
          "minimum": 0,
          "title": "Aftersequence",
          "type": "integer"
        },
        "target": {
          "$ref": "#/$defs/RecordingFocusTarget"
        }
      },
      "required": [
        "id",
        "title",
        "afterSequence",
        "target"
      ],
      "title": "RecordingCheckpoint",
      "type": "object"
    },
    "RecordingFocusTarget": {
      "additionalProperties": false,
      "description": "Mirrors the kit's ``DemoFocusTarget`` shape: what a checkpoint highlights.",
      "properties": {
        "surface": {
          "maxLength": 80,
          "minLength": 1,
          "title": "Surface",
          "type": "string"
        },
        "entityId": {
          "anyOf": [
            {
              "maxLength": 128,
              "minLength": 1,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Entityid"
        }
      },
      "required": [
        "surface"
      ],
      "title": "RecordingFocusTarget",
      "type": "object"
    },
    "SentimentEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "sentiment",
          "default": "sentiment",
          "title": "Type",
          "type": "string"
        },
        "messageId": {
          "anyOf": [
            {
              "maxLength": 128,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Messageid"
        },
        "score": {
          "maximum": 1,
          "minimum": -1,
          "title": "Score",
          "type": "number"
        },
        "magnitude": {
          "anyOf": [
            {
              "minimum": 0,
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Magnitude"
        },
        "sentiment": {
          "enum": [
            "POSITIVE",
            "NEUTRAL",
            "NEGATIVE"
          ],
          "title": "Sentiment",
          "type": "string"
        }
      },
      "required": [
        "score",
        "sentiment"
      ],
      "title": "SentimentEventPayload",
      "type": "object"
    },
    "SmartReplyEntryPayload": {
      "additionalProperties": false,
      "properties": {
        "replyId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Replyid",
          "type": "string"
        },
        "text": {
          "maxLength": 4000,
          "minLength": 1,
          "title": "Text",
          "type": "string"
        },
        "confidence": {
          "anyOf": [
            {
              "maximum": 1,
              "minimum": 0,
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Confidence"
        }
      },
      "required": [
        "replyId",
        "text"
      ],
      "title": "SmartReplyEntryPayload",
      "type": "object"
    },
    "SmartReplyEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "smart_reply",
          "default": "smart_reply",
          "title": "Type",
          "type": "string"
        },
        "replies": {
          "items": {
            "$ref": "#/$defs/SmartReplyEntryPayload"
          },
          "maxItems": 20,
          "title": "Replies",
          "type": "array"
        }
      },
      "required": [
        "replies"
      ],
      "title": "SmartReplyEventPayload",
      "type": "object"
    },
    "SuggestedActionPayload": {
      "additionalProperties": false,
      "properties": {
        "guideline": {
          "maxLength": 8000,
          "minLength": 1,
          "title": "Guideline",
          "type": "string"
        },
        "goalId": {
          "anyOf": [
            {
              "maxLength": 128,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Goalid"
        },
        "isChecklist": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Ischecklist"
        },
        "state": {
          "enum": [
            "NOT_STARTED",
            "ACTIVE",
            "DONE",
            "FAILED",
            "SKIPPED"
          ],
          "title": "State",
          "type": "string"
        }
      },
      "required": [
        "guideline",
        "state"
      ],
      "title": "SuggestedActionPayload",
      "type": "object"
    },
    "SuggestedQuestionPayload": {
      "additionalProperties": false,
      "properties": {
        "query": {
          "maxLength": 4000,
          "minLength": 1,
          "title": "Query",
          "type": "string"
        },
        "answer": {
          "default": "",
          "maxLength": 8000,
          "title": "Answer",
          "type": "string"
        }
      },
      "required": [
        "query"
      ],
      "title": "SuggestedQuestionPayload",
      "type": "object"
    },
    "SuggestedReplyPayload": {
      "additionalProperties": false,
      "properties": {
        "text": {
          "maxLength": 4000,
          "minLength": 1,
          "title": "Text",
          "type": "string"
        },
        "confidence": {
          "anyOf": [
            {
              "maximum": 1,
              "minimum": 0,
              "type": "number"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Confidence"
        }
      },
      "required": [
        "text"
      ],
      "title": "SuggestedReplyPayload",
      "type": "object"
    },
    "SummaryEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "summary",
          "default": "summary",
          "title": "Type",
          "type": "string"
        },
        "summaryId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Summaryid",
          "type": "string"
        },
        "sections": {
          "additionalProperties": {
            "type": "string"
          },
          "minProperties": 1,
          "title": "Sections",
          "type": "object"
        },
        "generator": {
          "anyOf": [
            {
              "maxLength": 200,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Generator"
        }
      },
      "required": [
        "summaryId",
        "sections"
      ],
      "title": "SummaryEventPayload",
      "type": "object"
    },
    "TextPart": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "text",
          "default": "text",
          "title": "Type",
          "type": "string"
        },
        "text": {
          "maxLength": 16000,
          "minLength": 1,
          "title": "Text",
          "type": "string"
        }
      },
      "required": [
        "text"
      ],
      "title": "TextPart",
      "type": "object"
    },
    "ToolExecutionEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "tool_execution",
          "default": "tool_execution",
          "title": "Type",
          "type": "string"
        },
        "execution": {
          "$ref": "#/$defs/ToolExecutionRecordPayload"
        }
      },
      "required": [
        "execution"
      ],
      "title": "ToolExecutionEventPayload",
      "type": "object"
    },
    "ToolExecutionRecordPayload": {
      "additionalProperties": false,
      "description": "Kit ``ToolExecutionRecord``: A1-normalized tool telemetry.\n\n``result_preview`` is the bounded, text-only projection for the\ntool-history view \u2014 never raw provider JSON, never tool arguments.\n``tool``/``action`` are short opaque names, never resource names.",
      "properties": {
        "executionId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Executionid",
          "type": "string"
        },
        "displayName": {
          "maxLength": 500,
          "minLength": 1,
          "title": "Displayname",
          "type": "string"
        },
        "tool": {
          "default": "",
          "maxLength": 200,
          "title": "Tool",
          "type": "string"
        },
        "action": {
          "default": "",
          "maxLength": 200,
          "title": "Action",
          "type": "string"
        },
        "state": {
          "enum": [
            "TRIGGERED",
            "RUNNING",
            "NEEDS_CONFIRMATION",
            "COMPLETED",
            "FAILED",
            "CANCELLED"
          ],
          "title": "State",
          "type": "string"
        },
        "toolDescription": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Tooldescription"
        },
        "parameterSummary": {
          "additionalProperties": {
            "type": "string"
          },
          "title": "Parametersummary",
          "type": "object"
        },
        "reviewParameters": {
          "additionalProperties": false,
          "maxProperties": 10,
          "patternProperties": {
            "^[a-z][a-z0-9_]{0,79}$": {
              "maxLength": 200,
              "type": "string"
            }
          },
          "title": "Reviewparameters",
          "type": "object"
        },
        "resultPreview": {
          "anyOf": [
            {
              "maxLength": 2000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Resultpreview"
        },
        "resultReceipt": {
          "anyOf": [
            {
              "maxLength": 2000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Resultreceipt"
        },
        "truncated": {
          "default": false,
          "title": "Truncated",
          "type": "boolean"
        },
        "error": {
          "anyOf": [
            {
              "maxLength": 500,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Error"
        },
        "retryable": {
          "anyOf": [
            {
              "type": "boolean"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Retryable"
        },
        "confirmationPrompt": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Confirmationprompt"
        },
        "executedAt": {
          "anyOf": [
            {
              "format": "date-time",
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Executedat"
        }
      },
      "required": [
        "executionId",
        "displayName",
        "state"
      ],
      "title": "ToolExecutionRecordPayload",
      "type": "object"
    },
    "TranslationEventPayload": {
      "additionalProperties": false,
      "description": "Live translation: correlated to\nits source utterance by ``message_id``; pending is client-inferred (turn\npresent, translation absent); re-emissions are latest-wins upserts.",
      "properties": {
        "type": {
          "const": "translation",
          "default": "translation",
          "title": "Type",
          "type": "string"
        },
        "messageId": {
          "anyOf": [
            {
              "maxLength": 128,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Messageid"
        },
        "originalText": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Originaltext"
        },
        "translatedText": {
          "maxLength": 4000,
          "minLength": 1,
          "title": "Translatedtext",
          "type": "string"
        },
        "sourceLanguage": {
          "anyOf": [
            {
              "maxLength": 35,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Sourcelanguage"
        },
        "targetLanguage": {
          "maxLength": 35,
          "minLength": 1,
          "title": "Targetlanguage",
          "type": "string"
        },
        "authorRole": {
          "anyOf": [
            {
              "enum": [
                "end_user",
                "human_agent",
                "automated_agent"
              ],
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Authorrole"
        }
      },
      "required": [
        "translatedText",
        "targetLanguage"
      ],
      "title": "TranslationEventPayload",
      "type": "object"
    },
    "WorkflowStateEventPayload": {
      "additionalProperties": false,
      "properties": {
        "type": {
          "const": "workflow_state",
          "default": "workflow_state",
          "title": "Type",
          "type": "string"
        },
        "workflow": {
          "$ref": "#/$defs/WorkflowStatePayload"
        }
      },
      "required": [
        "workflow"
      ],
      "title": "WorkflowStateEventPayload",
      "type": "object"
    },
    "WorkflowStatePayload": {
      "additionalProperties": false,
      "properties": {
        "workflowId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Workflowid",
          "type": "string"
        },
        "workflowDisplayName": {
          "maxLength": 500,
          "minLength": 1,
          "title": "Workflowdisplayname",
          "type": "string"
        },
        "executionState": {
          "enum": [
            "EXECUTION_STATE_UNSPECIFIED",
            "RUNNING",
            "COMPLETED",
            "FAILED",
            "PAUSED",
            "MANUALLY_EXITED"
          ],
          "title": "Executionstate",
          "type": "string"
        },
        "activeStepId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Activestepid",
          "type": "string"
        },
        "runId": {
          "anyOf": [
            {
              "maxLength": 300,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Runid"
        },
        "steps": {
          "items": {
            "$ref": "#/$defs/WorkflowStepPayload"
          },
          "maxItems": 100,
          "title": "Steps",
          "type": "array"
        }
      },
      "required": [
        "workflowId",
        "workflowDisplayName",
        "executionState",
        "activeStepId"
      ],
      "title": "WorkflowStatePayload",
      "type": "object"
    },
    "WorkflowStepPayload": {
      "additionalProperties": false,
      "properties": {
        "stepId": {
          "maxLength": 128,
          "minLength": 1,
          "title": "Stepid",
          "type": "string"
        },
        "stepTitle": {
          "maxLength": 500,
          "minLength": 1,
          "title": "Steptitle",
          "type": "string"
        },
        "description": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Description"
        },
        "state": {
          "enum": [
            "NOT_STARTED",
            "ACTIVE",
            "DONE",
            "FAILED",
            "SKIPPED"
          ],
          "title": "State",
          "type": "string"
        },
        "stepType": {
          "default": "STEP_TYPE_UNSPECIFIED",
          "enum": [
            "SYSTEM_ACTION",
            "INFORMATION_COLLECTION",
            "MANUAL_ACTION",
            "INFORMATIONAL_MESSAGE",
            "END_WORKFLOW",
            "STEP_TYPE_UNSPECIFIED"
          ],
          "title": "Steptype",
          "type": "string"
        },
        "suggestedReply": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Suggestedreply"
        },
        "verbatim": {
          "default": false,
          "title": "Verbatim",
          "type": "boolean"
        },
        "toolExecutionId": {
          "anyOf": [
            {
              "maxLength": 128,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Toolexecutionid"
        },
        "outcome": {
          "anyOf": [
            {
              "maxLength": 4000,
              "type": "string"
            },
            {
              "type": "null"
            }
          ],
          "default": null,
          "title": "Outcome"
        },
        "requiredVariables": {
          "items": {
            "type": "string"
          },
          "maxItems": 50,
          "title": "Requiredvariables",
          "type": "array"
        },
        "collectedVariables": {
          "additionalProperties": {
            "type": "string"
          },
          "title": "Collectedvariables",
          "type": "object"
        }
      },
      "required": [
        "stepId",
        "stepTitle",
        "state"
      ],
      "title": "WorkflowStepPayload",
      "type": "object"
    }
  },
  "additionalProperties": false,
  "properties": {
    "schemaVersion": {
      "const": "companion_recording_v1",
      "default": "companion_recording_v1",
      "title": "Schemaversion",
      "type": "string"
    },
    "package": {
      "maxLength": 128,
      "minLength": 1,
      "title": "Package",
      "type": "string"
    },
    "golden": {
      "anyOf": [
        {
          "maxLength": 128,
          "minLength": 1,
          "type": "string"
        },
        {
          "type": "null"
        }
      ],
      "default": null,
      "title": "Golden"
    },
    "recordedAt": {
      "format": "date-time",
      "title": "Recordedat",
      "type": "string"
    },
    "events": {
      "items": {
        "$ref": "#/$defs/CompanionEvent"
      },
      "title": "Events",
      "type": "array"
    },
    "checkpoints": {
      "items": {
        "$ref": "#/$defs/RecordingCheckpoint"
      },
      "title": "Checkpoints",
      "type": "array"
    }
  },
  "required": [
    "package",
    "recordedAt",
    "events"
  ],
  "title": "CompanionRecordingV1",
  "type": "object"
};
