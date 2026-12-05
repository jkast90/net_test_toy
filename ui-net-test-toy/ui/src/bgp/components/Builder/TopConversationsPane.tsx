import React from "react";
import TopItemsPane from "./TopItemsPane";
import { Conversation } from "./builderTypes";
import { formatBytes } from "../../../_common/utils/networkUtils";

interface TopConversationsPaneProps {
  conversations: Conversation[];
}

const TopConversationsPane: React.FC<TopConversationsPaneProps> = ({ conversations }) => {
  return (
    <TopItemsPane
      data={conversations}
      columns={[
        { key: "pair", header: "Conversation" },
        {
          key: "bytes",
          header: "Bytes",
          render: (conv) => formatBytes(conv.bytes),
        },
        { key: "packets", header: "Packets" },
        { key: "flows", header: "Flows" },
      ]}
      emptyMessage="No conversations detected"
    />
  );
};

export default TopConversationsPane;
