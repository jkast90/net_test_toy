import React from "react";
import TopItemsPane from "./TopItemsPane";
import { TopTalker } from "./builderTypes";
import { formatBytes } from "../../../_common/utils/networkUtils";

interface TopTalkersPaneProps {
  topTalkers: TopTalker[];
}

const TopTalkersPane: React.FC<TopTalkersPaneProps> = ({ topTalkers }) => {
  return (
    <TopItemsPane
      data={topTalkers}
      columns={[
        { key: "address", header: "Address" },
        {
          key: "bytes",
          header: "Bytes",
          render: (talker) => formatBytes(talker.bytes),
        },
        { key: "packets", header: "Packets" },
        { key: "flows", header: "Flows" },
      ]}
      emptyMessage="No traffic data available"
    />
  );
};

export default TopTalkersPane;
