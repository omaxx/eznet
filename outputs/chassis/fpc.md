## show chassis fpc | display xml
```xml
<rpc-reply xmlns:junos="http://xml.juniper.net/junos/24.4R1-S2.9/junos">
    <fpc-information xmlns="http://xml.juniper.net/junos/24.4R0/junos-chassis" junos:style="brief">
        <fpc>
            <slot>0</slot>
            <state>Online</state>
            <temperature junos:celsius="0">Testing</temperature>
            <cpu-total>3</cpu-total>
            <cpu-interrupt>0</cpu-interrupt>
            <cpu-1min-avg>2</cpu-1min-avg>
            <cpu-5min-avg>2</cpu-5min-avg>
            <cpu-15min-avg>2</cpu-15min-avg>
            <memory-dram-size>511</memory-dram-size>
            <memory-heap-utilization>32</memory-heap-utilization>
            <memory-buffer-utilization>0</memory-buffer-utilization>
        </fpc>
        <fpc>
            <slot>1</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>2</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>3</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>4</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>5</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>6</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>7</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>8</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>9</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>10</slot>
            <state>Empty</state>
        </fpc>
        <fpc>
            <slot>11</slot>
            <state>Empty</state>
        </fpc>
    </fpc-information>
    <cli>
        <banner></banner>
    </cli>
</rpc-reply>
```

## show chassis fpc pic-status | display xml
```xml
<rpc-reply xmlns:junos="http://xml.juniper.net/junos/24.4R1-S2.9/junos">
    <fpc-information xmlns="http://xml.juniper.net/junos/24.4R0/junos-chassis" junos:style="pic-style">
        <fpc>
            <slot>0</slot>
            <state>Online</state>
            <description>Virtual FPC</description>
            <pic>
                <pic-slot>0</pic-slot>
                <pic-state>Online</pic-state>
                <pic-type>Virtual</pic-type>
            </pic>
        </fpc>
    </fpc-information>
    <cli>
        <banner></banner>
    </cli>
</rpc-reply>
```
