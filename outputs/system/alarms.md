## show system alarms | display xml
```xml
<rpc-reply xmlns:junos="http://xml.juniper.net/junos/24.4R1-S2.9/junos">
    <alarm-information xmlns="http://xml.juniper.net/junos/24.4R0/junos-alarm">
        <alarm-summary>
            <active-alarm-count>2</active-alarm-count>
        </alarm-summary>
        <alarm-detail>
            <alarm-time junos:seconds="1797141652">
                2026-12-13 06:00:52 UTC
            </alarm-time>
            <alarm-class>Minor</alarm-class>
            <alarm-description>L2 and L3 Filters(250) usage requires a license</alarm-description>
            <alarm-short-description>L2 and L3 Filters</alarm-short-description>
            <alarm-type>System</alarm-type>
        </alarm-detail>
        <alarm-detail>
            <alarm-time junos:seconds="1796606287">
                2026-12-07 01:18:07 UTC
            </alarm-time>
            <alarm-class>Minor</alarm-class>
            <alarm-description>Rescue configuration is not set</alarm-description>
            <alarm-short-description>no-rescue</alarm-short-description>
            <alarm-type>Configuration</alarm-type>
        </alarm-detail>
    </alarm-information>
    <cli>
        <banner></banner>
    </cli>
</rpc-reply>
```
