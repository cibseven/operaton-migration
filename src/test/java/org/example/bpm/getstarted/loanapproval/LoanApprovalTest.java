/*
 * Copyright CIB software GmbH and/or licensed to CIB software GmbH
 * under one or more contributor license agreements. See the NOTICE file
 * distributed with this work for additional information regarding copyright
 * ownership. CIB software licenses this file to you under the Apache License,
 * Version 2.0; you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */
package org.example.bpm.getstarted.loanapproval;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

import org.junit.jupiter.api.Test;
import org.operaton.bpm.engine.HistoryService;
import org.operaton.bpm.engine.ManagementService;
import org.operaton.bpm.engine.ProcessEngine;
import org.operaton.bpm.engine.runtime.Job;
import org.operaton.bpm.engine.runtime.ProcessInstance;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;

/**
 * Starts the Spring application context with the process engine and runs both
 * processes: the one from loanApproval.bpmn and the one from {@link LoanApprovalModel}.
 */
class LoanApprovalTest {

  @Test
  void loanApprovalProcessesComplete() {
    try (AnnotationConfigApplicationContext context = new AnnotationConfigApplicationContext(LoanApplicationContext.class)) {
      ProcessEngine processEngine = context.getBean(ProcessEngine.class);
      HistoryService historyService = processEngine.getHistoryService();
      ManagementService managementService = processEngine.getManagementService();

      // the Starter bean started loanApproval.bpmn; its service task is synchronous
      assertEquals(1, historyService.createHistoricProcessInstanceQuery()
          .processDefinitionKey("loanApproval").finished().count());

      processEngine.getRepositoryService().createDeployment()
          .addModelInstance(LoanApprovalModel.PROCESS_KEY + ".bpmn", LoanApprovalModel.create())
          .deploy();
      ProcessInstance processInstance = processEngine.getRuntimeService()
          .startProcessInstanceByKey(LoanApprovalModel.PROCESS_KEY);

      // asyncBefore on the service task: the process waits in a job
      Job job = managementService.createJobQuery().processInstanceId(processInstance.getId()).singleResult();
      assertNotNull(job);
      managementService.executeJob(job.getId());

      assertEquals(1, historyService.createHistoricProcessInstanceQuery()
          .processInstanceId(processInstance.getId()).finished().count());
    }
  }
}
